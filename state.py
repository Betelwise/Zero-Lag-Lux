from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np
import serial
import sounddevice as sd

from config import DEFAULT_FREQ_BOUNDARIES, NUM_LIGHTS, SPECTRUM_POINTS


@dataclass
class AppState:
    audio_stream: Optional[sd.InputStream] = None
    serial_connection: Optional[serial.Serial] = None
    running: bool = False
    device_index: Optional[int] = None
    channel_values: List[float] = field(default_factory=lambda: [0.0] * NUM_LIGHTS)
    gains: List[float] = field(default_factory=lambda: [0.1] * NUM_LIGHTS)
    thresholds: List[float] = field(default_factory=lambda: [0.1] * NUM_LIGHTS)
    freq_boundaries: List[float] = field(default_factory=lambda: DEFAULT_FREQ_BOUNDARIES.copy())
    spectrum_values: np.ndarray = field(default_factory=lambda: np.zeros(SPECTRUM_POINTS))
