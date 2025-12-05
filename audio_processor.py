import numpy as np

from config import (
    NUM_LIGHTS,
    SPECTRUM_FILTER_KERNEL,
    SPECTRUM_FILTER_WINDOW,
    SPECTRUM_FREQS,
    SPECTRUM_SMOOTHING,
    SYNC_BYTE,
)
from serial_interface import send_channel_values
from state import AppState


class AudioProcessor:
    def __init__(self, state: AppState) -> None:
        self.state = state

    def callback(self, indata, frames, time, status) -> None:  # type: ignore[override]
        if status:
            print(status)

        audio_data = indata[:, 0]
        fft_data = np.abs(np.fft.rfft(audio_data * np.hanning(len(audio_data))))
        fft_freqs = np.fft.rfftfreq(len(audio_data), d=1 / 44100)

        current_values = []
        for idx in range(NUM_LIGHTS):
            low_f = self.state.freq_boundaries[idx]
            high_f = self.state.freq_boundaries[idx + 1]
            bin_idx = np.where((fft_freqs >= low_f) & (fft_freqs <= high_f))[0]

            if len(bin_idx) > 0:
                val = np.mean(fft_data[bin_idx]) * self.state.gains[idx]
                if val < self.state.thresholds[idx]:
                    val = 0
                current_values.append(min(max(val, 0), 1.0))
            else:
                current_values.append(0.0)

        self.state.channel_values = current_values

        interp_vals = np.interp(SPECTRUM_FREQS, fft_freqs, fft_data, left=0, right=0)
        max_interp = np.max(interp_vals)
        if max_interp > 0:
            interp_vals = interp_vals / max_interp
        if SPECTRUM_FILTER_WINDOW > 1:
            interp_vals = np.convolve(interp_vals, SPECTRUM_FILTER_KERNEL, mode="same")

        self.state.spectrum_values = (
            (SPECTRUM_SMOOTHING * self.state.spectrum_values)
            + ((1 - SPECTRUM_SMOOTHING) * interp_vals)
        )

        send_channel_values(self.state.serial_connection, current_values, SYNC_BYTE)
