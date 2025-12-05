from typing import List, Optional

import serial


def connect_serial_port(port: str, baud_rate: int) -> Optional[serial.Serial]:
    try:
        connection = serial.Serial(port, baud_rate, timeout=0)
        print(f"Connected to {port}")
        return connection
    except Exception as exc:  # noqa: BLE001
        print(f"Failed to connect serial: {exc}")
        return None


def close_serial_port(connection: Optional[serial.Serial]) -> None:
    if connection and connection.is_open:
        connection.close()


def send_channel_values(connection: Optional[serial.Serial], values: List[float], sync_byte: int) -> None:
    if not connection or not connection.is_open:
        return

    data_packet = [sync_byte]
    for value in values:
        byte_val = int(max(0.0, min(1.0, value)) * 254)
        data_packet.append(byte_val)

    try:
        connection.write(bytearray(data_packet))
    except Exception as exc:  # noqa: BLE001
        print(f"Serial Error: {exc}")
