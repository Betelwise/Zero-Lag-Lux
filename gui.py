import dearpygui.dearpygui as dpg
import sounddevice as sd

from audio_processor import AudioProcessor
from config import BAUD_RATE, MAX_FREQ, NUM_LIGHTS, SPECTRUM_FREQ_LIST
from device_utils import (
    get_audio_device_inventory,
    list_serial_ports,
    print_audio_devices,
    resolve_device_selection,
)
from serial_interface import close_serial_port, connect_serial_port
from state import AppState

app_state = AppState()
audio_processor = AudioProcessor(app_state)


def update_devices() -> None:
    names, devices, host_apis = get_audio_device_inventory()
    dpg.configure_item("audio_combo", items=names)
    print_audio_devices(devices, host_apis)

    ports = list_serial_ports()
    dpg.configure_item("serial_combo", items=ports)
    print("Available serial ports:", ports)


def start_stream(sender, app_data) -> None:  # noqa: ARG001
    dev_name = dpg.get_value("audio_combo")
    if not dev_name:
        print("No audio device selected.")
        return

    selection = resolve_device_selection(dev_name)
    if not selection:
        print(f"Could not find device ID for {dev_name}")
        return

    port = dpg.get_value("serial_combo")
    if port:
        close_serial_port(app_state.serial_connection)
        app_state.serial_connection = connect_serial_port(port, BAUD_RATE)

    device_info = selection.devices[selection.device_id]
    is_output = device_info.get("max_input_channels", 0) == 0
    is_wasapi = device_info.get("hostapi") == selection.wasapi_index

    channels = 1
    extra_settings = None

    if is_output:
        if is_wasapi:
            print(f"Attempting WASAPI Loopback for {device_info.get('name', '<unknown>')}")
            channels = 2
            extra_settings = sd.WasapiSettings(exclusive=False)
            extra_settings.loopback = True
        else:
            print("Error: Cannot record from output device without WASAPI. Please select a WASAPI-compatible device.")
            return

    try:
        app_state.audio_stream = sd.InputStream(
            device=selection.device_id,
            channels=channels,
            samplerate=44100,
            blocksize=1024,
            callback=audio_processor.callback,
            extra_settings=extra_settings,
        )
        app_state.audio_stream.start()
        app_state.running = True
        dpg.configure_item("status_text", default_value="Status: Running", color=(0, 255, 0))
    except Exception as exc:  # noqa: BLE001
        print(f"Audio Error: {exc}")
        app_state.running = False


def stop_stream() -> None:
    if app_state.audio_stream:
        app_state.audio_stream.stop()
        app_state.audio_stream.close()
        app_state.audio_stream = None

    if app_state.serial_connection:
        close_serial_port(app_state.serial_connection)
        app_state.serial_connection = None

    app_state.running = False
    dpg.configure_item("status_text", default_value="Status: Stopped", color=(255, 0, 0))


def update_params(sender, app_data, user_data) -> None:  # noqa: ARG001
    idx, param_type = user_data
    if param_type == "gain":
        app_state.gains[idx] = app_data
    elif param_type == "thresh":
        app_state.thresholds[idx] = app_data


def get_color(val):
    val = max(0.0, min(1.0, val))
    if val < 0.5:
        t = val * 2
        r = 0
        g = int(255 * t)
        b = int(255 * (1 - t))
    else:
        t = (val - 0.5) * 2
        r = int(255 * t)
        g = int(255 * (1 - t))
        b = 0
    return (r, g, b, 255)


def range_label(idx: int) -> str:
    return f"{int(app_state.freq_boundaries[idx])}-{int(app_state.freq_boundaries[idx + 1])}Hz"


def refresh_range_labels() -> None:
    for idx in range(NUM_LIGHTS):
        tag = f"label_{idx}"
        if dpg.does_item_exist(tag):
            dpg.configure_item(tag, default_value=range_label(idx))


def freq_boundary_drag_callback(sender, app_data, user_data) -> None:  # noqa: ARG001
    idx = user_data
    new_val = dpg.get_value(sender)
    min_limit = 10 if idx == 0 else app_state.freq_boundaries[idx - 1] + 1
    max_limit = (
        MAX_FREQ if idx == len(app_state.freq_boundaries) - 1 else app_state.freq_boundaries[idx + 1] - 1
    )
    clamped = max(min(new_val, max_limit), min_limit)
    app_state.freq_boundaries[idx] = clamped
    dpg.set_value(sender, clamped)
    refresh_range_labels()


def main() -> None:
    dpg.create_context()

    with dpg.window(tag="Primary Window"):
        dpg.add_text("Physics Audio-Light Controller", color=(0, 255, 255))
        dpg.add_separator()

        with dpg.group(horizontal=True):
            dpg.add_combo(label="Audio Source", tag="audio_combo", width=300)
            dpg.add_combo(label="Serial Port", tag="serial_combo", width=100)
            dpg.add_button(label="Refresh", callback=update_devices)

        with dpg.group(horizontal=True):
            dpg.add_button(label="START", callback=start_stream, width=100)
            dpg.add_button(label="STOP", callback=stop_stream, width=100)
            dpg.add_text("Status: Stopped", tag="status_text", color=(255, 0, 0))

        dpg.add_separator()

        labels = [range_label(i) for i in range(NUM_LIGHTS)]

        with dpg.table(
            header_row=True,
            borders_innerH=True,
            borders_outerH=True,
            borders_innerV=True,
            borders_outerV=True,
        ):
            dpg.add_table_column(label="Channel")
            dpg.add_table_column(label="Level Monitor")
            dpg.add_table_column(label="Gain (Sens)")
            dpg.add_table_column(label="Threshold (Gate)")

            for idx in range(NUM_LIGHTS):
                with dpg.table_row():
                    dpg.add_text(labels[idx], tag=f"label_{idx}")
                    progress = dpg.add_progress_bar(tag=f"prog_{idx}", default_value=0.0, width=-1)

                    with dpg.theme(tag=f"theme_{idx}"):
                        with dpg.theme_component(dpg.mvProgressBar):
                            dpg.add_theme_color(dpg.mvThemeCol_PlotHistogram, (0, 0, 255, 255), tag=f"theme_color_{idx}")
                            dpg.add_theme_color(dpg.mvThemeCol_FrameBg, (40, 40, 40, 255))
                    dpg.bind_item_theme(progress, f"theme_{idx}")

                    dpg.add_slider_float(
                        default_value=app_state.gains[idx],
                        min_value=0.003,
                        max_value=1.0,
                        callback=update_params,
                        user_data=(idx, "gain"),
                        width=-1,
                    )
                    dpg.add_slider_float(
                        default_value=app_state.thresholds[idx],
                        min_value=0.0,
                        max_value=0.5,
                        callback=update_params,
                        user_data=(idx, "thresh"),
                        width=-1,
                    )

        dpg.add_separator()
        dpg.add_text("Simulation Lights")

        with dpg.drawlist(width=800, height=100):
            canvas_width = 800
            spacing = canvas_width / NUM_LIGHTS
            for idx in range(NUM_LIGHTS):
                x_pos = (idx * spacing) + (spacing / 2)
                dpg.draw_circle((x_pos, 50), 30, fill=(0, 0, 0, 255), color=(255, 255, 255, 255), tag=f"light_{idx}")

        dpg.add_separator()
        dpg.add_text("Spectrum Analyzer")

        with dpg.plot(label="Spectrum", height=250, width=-1, tag="spectrum_plot") as plot_id:
            x_axis = dpg.add_plot_axis(dpg.mvXAxis, label="Frequency (Hz)", tag="spec_x_axis")
            y_axis = dpg.add_plot_axis(dpg.mvYAxis, label="Normalized Magnitude", tag="spec_y_axis")
            dpg.set_axis_limits(x_axis, 0, MAX_FREQ)
            dpg.set_axis_limits(y_axis, 0, 1)
            dpg.add_line_series(
                SPECTRUM_FREQ_LIST,
                app_state.spectrum_values.tolist(),
                label="Spectrum",
                parent=y_axis,
                tag="spectrum_series",
            )
            for idx in range(1, len(app_state.freq_boundaries) - 1):
                dpg.add_drag_line(
                    parent=plot_id,
                    tag=f"boundary_line_{idx}",
                    vertical=True,
                    label=f"B{idx}",
                    default_value=app_state.freq_boundaries[idx],
                    callback=freq_boundary_drag_callback,
                    user_data=idx,
                    color=(255, 255, 0, 200),
                )

    dpg.create_viewport(title="Light Controller", width=800, height=600)
    dpg.setup_dearpygui()
    dpg.show_viewport()
    update_devices()

    while dpg.is_dearpygui_running():
        if app_state.running:
            for idx in range(NUM_LIGHTS):
                val = app_state.channel_values[idx]
                dpg.set_value(f"prog_{idx}", val)
                color = get_color(val)
                dpg.configure_item(f"theme_color_{idx}", value=color)
                dpg.configure_item(f"light_{idx}", fill=color)

        dpg.set_value("spectrum_series", [SPECTRUM_FREQ_LIST, app_state.spectrum_values.tolist()])
        dpg.render_dearpygui_frame()

    stop_stream()
    dpg.destroy_context()


if __name__ == "__main__":
    main()