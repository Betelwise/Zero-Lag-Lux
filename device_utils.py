from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import serial.tools.list_ports
import sounddevice as sd


@dataclass
class DeviceSelection:
    device_id: int
    devices: Sequence[dict]
    host_apis: Sequence[dict]
    wasapi_index: int


def get_audio_device_inventory() -> Tuple[List[str], Sequence[dict], Sequence[dict]]:
    devices = sd.query_devices()
    host_apis = sd.query_hostapis()
    unique_names = sorted(
        list(
            {
                d["name"]
                for d in devices
                if d.get("max_input_channels", 0) > 0 or d.get("max_output_channels", 0) > 0
            }
        )
    )
    return unique_names, devices, host_apis


def print_audio_devices(devices: Sequence[dict], host_apis: Sequence[dict]) -> None:
    print("Available audio devices:")
    for idx, device in enumerate(devices):
        name = device.get("name", "<unknown>")
        max_in = device.get("max_input_channels", 0)
        max_out = device.get("max_output_channels", 0)
        hostapi_idx = device.get("hostapi", -1)
        hostapi_name = host_apis[hostapi_idx]["name"] if 0 <= hostapi_idx < len(host_apis) else "N/A"
        print(f"  [{idx}] {name}  (MaxIn={max_in} MaxOut={max_out})  HostAPI={hostapi_name}")


def list_serial_ports() -> List[str]:
    return [port.device for port in serial.tools.list_ports.comports()]


def resolve_device_selection(dev_name: str) -> Optional[DeviceSelection]:
    devices = sd.query_devices()
    host_apis = sd.query_hostapis()
    wasapi_index = next((i for i, api in enumerate(host_apis) if "WASAPI" in api.get("name", "")), -1)

    selected_id = -1
    if wasapi_index != -1:
        for idx, device in enumerate(devices):
            if device.get("name") == dev_name and device.get("hostapi") == wasapi_index:
                selected_id = idx
                break

    if selected_id == -1:
        for idx, device in enumerate(devices):
            if device.get("name") == dev_name and (
                device.get("max_input_channels", 0) > 0 or device.get("max_output_channels", 0) > 0
            ):
                selected_id = idx
                break

    if selected_id == -1:
        return None

    return DeviceSelection(device_id=selected_id, devices=devices, host_apis=host_apis, wasapi_index=wasapi_index)
