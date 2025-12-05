import dearpygui.dearpygui as dpg
import numpy as np
import sounddevice as sd
import serial
import serial.tools.list_ports
import threading
import struct

# --- CONFIGURATION ---
BAUD_RATE = 115200
MAX_FREQ = 5000
freq_boundaries = [20, 60, 150, 300, 1000, MAX_FREQ]
NUM_LIGHTS = len(freq_boundaries) - 1
SYNC_BYTE = 255  # Header byte for serial protocol
SPECTRUM_POINTS = 1024*8
SPECTRUM_SMOOTHING = 0.40  # 0=no smoothing, 0.99=very smooth
SPECTRUM_FILTER_WINDOW = 7
SPECTRUM_FILTER_KERNEL = np.ones(SPECTRUM_FILTER_WINDOW) / SPECTRUM_FILTER_WINDOW
spectrum_freqs = np.linspace(0, MAX_FREQ, SPECTRUM_POINTS)
spectrum_freq_list = spectrum_freqs.tolist()
spectrum_values = np.zeros(SPECTRUM_POINTS)

# --- STATE VARIABLES ---
audio_stream = None
ser = None
running = False
device_index = None
channel_values = [0.0] * NUM_LIGHTS
gains = [0.1] * NUM_LIGHTS # Sensitivity for each channel
thresholds = [0.1] * NUM_LIGHTS # Noise gate

# --- AUDIO PROCESSING ---
def audio_callback(indata, frames, time, status):
    """
    Real-time audio processing.
    1. Compute FFT.
    2. Calculate energy per frequency bin.
    3. Send data to Serial.
    """
    if status:
        print(status)
    
    # 1. FFT Calculation
    # Convert input to mono and get magnitude
    audio_data = indata[:, 0] 
    fft_data = np.abs(np.fft.rfft(audio_data * np.hanning(len(audio_data))))
    fft_freqs = np.fft.rfftfreq(len(audio_data), d=1/44100)

    # 2. Map FFT to Light Channels
    current_values = []
    
    for i in range(NUM_LIGHTS):
        low_f = freq_boundaries[i]
        high_f = freq_boundaries[i + 1]
        idx = np.where((fft_freqs >= low_f) & (fft_freqs <= high_f))[0]
        
        if len(idx) > 0:
            # Average magnitude in this range
            val = np.mean(fft_data[idx])
            
            # Apply Gain
            val = val * gains[i]
            
            # Apply Threshold (Noise Gate)
            if val < thresholds[i]:
                val = 0
            
            # Clamp to 0-1 for UI, 0-254 for Serial
            # (We use 255 as Sync byte, so max data is 254)
            val_clamped = min(max(val, 0), 1.0)
            current_values.append(val_clamped)
        else:
            current_values.append(0.0)

    # Update Global State for UI/Spectrum
    global channel_values, spectrum_values
    channel_values = current_values
    interp_vals = np.interp(spectrum_freqs, fft_freqs, fft_data, left=0, right=0)
    max_interp = np.max(interp_vals)
    if max_interp > 0:
        interp_vals = interp_vals / max_interp
    if SPECTRUM_FILTER_WINDOW > 1:
        interp_vals = np.convolve(interp_vals, SPECTRUM_FILTER_KERNEL, mode="same")
    spectrum_values = (SPECTRUM_SMOOTHING * spectrum_values) + ((1 - SPECTRUM_SMOOTHING) * interp_vals)

    # 3. Serial Communication
    # Protocol: [SYNC_BYTE, Val1, Val2, Val3, Val4, Val5]
    if ser and ser.is_open:
        data_packet = [SYNC_BYTE]
        for v in current_values:
            # Map 0.0-1.0 to 0-254
            byte_val = int(v * 254)
            data_packet.append(byte_val)
        
        try:
            ser.write(bytearray(data_packet))
        except Exception as e:
            print(f"Serial Error: {e}")

# --- GUI FUNCTIONS ---
def update_devices():
    """Refreshes list of Audio APIs and Serial Ports"""
    # Audio Devices
    devices = sd.query_devices()
    host_apis = sd.query_hostapis()

    # Get unique names for input devices to avoid duplicates (MME, WASAPI, etc.)
    # Include output devices for loopback support
    unique_names = sorted(list(set([d['name'] for d in devices if d['max_input_channels'] > 0 or d['max_output_channels'] > 0])))
    dpg.configure_item("audio_combo", items=unique_names)

    # Also print full device list to console for debugging/selection
    print("Available audio devices:")
    for i, d in enumerate(devices):
        name = d.get('name', '<unknown>')
        max_in = d.get('max_input_channels', 0)
        max_out = d.get('max_output_channels', 0)
        hostapi = 'N/A'
        try:
            hostapi = host_apis[d['hostapi']]['name']
        except Exception:
            pass
        print(f"  [{i}] {name}  (MaxIn={max_in} MaxOut={max_out})  HostAPI={hostapi}")

    # Serial Ports
    ports = [p.device for p in serial.tools.list_ports.comports()]
    dpg.configure_item("serial_combo", items=ports)
    print("Available serial ports:", ports)

def start_stream(sender, app_data):
    global audio_stream, ser, running, device_index
    
    # Get Audio Device ID
    dev_name = dpg.get_value("audio_combo")
    if not dev_name: 
        print("No audio device selected.")
        return
    
    # Match name back to ID, preferring WASAPI for lower latency
    devices = sd.query_devices()
    host_apis = sd.query_hostapis()
    
    selected_id = -1
    wasapi_index = -1
    
    # Find WASAPI host api index
    for i, api in enumerate(host_apis):
        if "WASAPI" in api['name']:
            wasapi_index = i
            break

    # First pass: try to find WASAPI device with this name
    if wasapi_index != -1:
        for i, d in enumerate(devices):
            if d['name'] == dev_name and d['hostapi'] == wasapi_index:
                selected_id = i
                break
    
    # Second pass: if not found, just take the first match
    if selected_id == -1:
        for i, d in enumerate(devices):
            if d['name'] == dev_name and (d['max_input_channels'] > 0 or d['max_output_channels'] > 0):
                selected_id = i
                break
            
    if selected_id == -1:
        print(f"Could not find device ID for {dev_name}")
        return
            
    # Connect Serial (Optional)
    port = dpg.get_value("serial_combo")
    if port:
        try:
            ser = serial.Serial(port, BAUD_RATE, timeout=0)
            print(f"Connected to {port}")
        except Exception as e:
            print(f"Failed to connect serial: {e}")
            ser = None

    # Configure Stream Parameters
    device_info = devices[selected_id]
    is_output = device_info['max_input_channels'] == 0
    is_wasapi = (device_info['hostapi'] == wasapi_index)
    
    channels = 1
    extra_settings = None
    
    if is_output:
        if is_wasapi:
            print(f"Attempting WASAPI Loopback for {device_info['name']}")
            # Loopback usually requires stereo (2 channels)
            channels = 2 
            # WasapiSettings(loopback=True) is not supported in __init__ in some versions
            extra_settings = sd.WasapiSettings(exclusive=False)
            extra_settings.loopback = True
        else:
            print("Error: Cannot record from output device without WASAPI. Please select a WASAPI-compatible device.")
            return

    # Start Audio Stream
    try:
        # Blocksize implies latency. 1024 samples @ 44.1k is ~23ms
        # Lowering to 512 is ~11ms but requires faster CPU processing
        audio_stream = sd.InputStream(
            device=selected_id,
            channels=channels,
            samplerate=44100,
            blocksize=1024, 
            callback=audio_callback,
            extra_settings=extra_settings
        )
        audio_stream.start()
        running = True
        dpg.configure_item("status_text", default_value="Status: Running", color=(0, 255, 0))
    except Exception as e:
        print(f"Audio Error: {e}")
        running = False

def stop_stream():
    global audio_stream, ser, running
    if audio_stream:
        audio_stream.stop()
        audio_stream.close()
    if ser:
        ser.close()
    running = False
    dpg.configure_item("status_text", default_value="Status: Stopped", color=(255, 0, 0))

def update_params(sender, app_data, user_data):
    """Updates gains/thresholds from sliders"""
    idx, type_ = user_data
    if type_ == "gain":
        gains[idx] = app_data
    elif type_ == "thresh":
        thresholds[idx] = app_data

def get_color(val):
    """
    Maps value 0.0-1.0 to Blue->Green->Red gradient.
    Returns (r, g, b, a)
    """
    val = max(0.0, min(1.0, val))
    if val < 0.5:
        # Blue to Green
        t = val * 2
        r = 0
        g = int(255 * t)
        b = int(255 * (1 - t))
    else:
        # Green to Red
        t = (val - 0.5) * 2
        r = int(255 * t)
        g = int(255 * (1 - t))
        b = 0
    return (r, g, b, 255)


def range_label(idx):
    return f"{int(freq_boundaries[idx])}-{int(freq_boundaries[idx + 1])}Hz"


def refresh_range_labels():
    for i in range(NUM_LIGHTS):
        tag = f"label_{i}"
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, default_value=range_label(i))


def freq_boundary_drag_callback(sender, app_data, user_data):
    idx = user_data
    new_val = dpg.get_value(sender)
    min_limit = 10 if idx == 0 else freq_boundaries[idx - 1] + 1
    max_limit = MAX_FREQ if idx == len(freq_boundaries) - 1 else freq_boundaries[idx + 1] - 1
    clamped = max(min(new_val, max_limit), min_limit)
    freq_boundaries[idx] = clamped
    dpg.set_value(sender, clamped)
    refresh_range_labels()

# --- GUI LOOP ---
def main():
    dpg.create_context()
    
    with dpg.window(tag="Primary Window"):
        dpg.add_text("Physics Audio-Light Controller", color=(0, 255, 255))
        dpg.add_separator()
        
        # Connection Settings
        with dpg.group(horizontal=True):
            dpg.add_combo(label="Audio Source", tag="audio_combo", width=300)
            dpg.add_combo(label="Serial Port", tag="serial_combo", width=100)
            dpg.add_button(label="Refresh", callback=update_devices)

        with dpg.group(horizontal=True):
            dpg.add_button(label="START", callback=start_stream, width=100)
            dpg.add_button(label="STOP", callback=stop_stream, width=100)
            dpg.add_text("Status: Stopped", tag="status_text", color=(255, 0, 0))

        dpg.add_separator()
        
        # Channel Controls
        labels = [range_label(i) for i in range(NUM_LIGHTS)]
        
        with dpg.table(header_row=True, borders_innerH=True, borders_outerH=True, borders_innerV=True, borders_outerV=True):
            dpg.add_table_column(label="Channel")
            dpg.add_table_column(label="Level Monitor")
            dpg.add_table_column(label="Gain (Sens)")
            dpg.add_table_column(label="Threshold (Gate)")
            
            for i in range(NUM_LIGHTS):
                with dpg.table_row():
                    dpg.add_text(labels[i], tag=f"label_{i}")
                    # Progress bar for visualization
                    pb = dpg.add_progress_bar(tag=f"prog_{i}", default_value=0.0, width=-1)
                    
                    # Theme for dynamic coloring
                    with dpg.theme(tag=f"theme_{i}"):
                        with dpg.theme_component(dpg.mvProgressBar):
                            dpg.add_theme_color(dpg.mvThemeCol_PlotHistogram, (0, 0, 255, 255), tag=f"theme_color_{i}")
                            dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (40, 40, 40, 255))
                    dpg.bind_item_theme(pb, f"theme_{i}")

                    # Gain Slider
                    dpg.add_slider_float(default_value=gains[i], min_value=0.003, max_value=1.0, 
                                       callback=update_params, user_data=(i, "gain"), width=-1)
                    # Threshold Slider
                    dpg.add_slider_float(default_value=thresholds[i], min_value=0.0, max_value=0.5, 
                                       callback=update_params, user_data=(i, "thresh"), width=-1)

        dpg.add_separator()
        dpg.add_text("Simulation Lights")
        
        # Simulation Area
        with dpg.drawlist(width=800, height=100):
            # Draw 5 circles
            # We'll distribute them evenly
            canvas_width = 800
            spacing = canvas_width / NUM_LIGHTS
            for i in range(NUM_LIGHTS):
                x = (i * spacing) + (spacing / 2)
                y = 50
                dpg.draw_circle((x, y), 30, fill=(0, 0, 0, 255), color=(255, 255, 255, 255), tag=f"light_{i}")

        dpg.add_separator()
        dpg.add_text("Spectrum Analyzer")

        with dpg.plot(label="Spectrum", height=250, width=-1, tag="spectrum_plot") as plot_id:
            x_axis = dpg.add_plot_axis(dpg.mvXAxis, label="Frequency (Hz)", tag="spec_x_axis")
            y_axis = dpg.add_plot_axis(dpg.mvYAxis, label="Normalized Magnitude", tag="spec_y_axis")
            dpg.set_axis_limits(x_axis, 0, MAX_FREQ)
            dpg.set_axis_limits(y_axis, 0, 1)
            dpg.add_line_series(spectrum_freq_list, spectrum_values.tolist(), label="Spectrum", parent=y_axis, tag="spectrum_series")
            for idx in range(1, len(freq_boundaries) - 1):
                dpg.add_drag_line(parent=plot_id,
                                  tag=f"boundary_line_{idx}",
                                  vertical=True,
                                  label=f"B{idx}",
                                  default_value=freq_boundaries[idx],
                                  callback=freq_boundary_drag_callback,
                                  user_data=idx,
                                  color=(255, 255, 0, 200))

    dpg.create_viewport(title='Light Controller', width=800, height=600)
    dpg.setup_dearpygui()
    dpg.show_viewport()
    update_devices()

    # Render Loop
    while dpg.is_dearpygui_running():
        # Update Visualization at 60FPS (decoupled from audio rate)
        if running:
            for i in range(NUM_LIGHTS):
                val = channel_values[i]
                dpg.set_value(f"prog_{i}", val)
                
                # Calculate Color
                col = get_color(val)
                
                # Update Progress Bar Theme Color
                dpg.configure_item(f"theme_color_{i}", value=col)
                
                # Update Simulation Light Fill
                dpg.configure_item(f"light_{i}", fill=col)

        dpg.set_value("spectrum_series", [spectrum_freq_list, spectrum_values.tolist()])
        
        dpg.render_dearpygui_frame()

    stop_stream()
    dpg.destroy_context()

if __name__ == "__main__":
    main()