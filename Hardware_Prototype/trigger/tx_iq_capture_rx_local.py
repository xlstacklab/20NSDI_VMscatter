from __future__ import annotations

import argparse
import time
from pathlib import Path

import adi
import numpy as np


AD936X_DAC_SCALE = 2**14


def load_iq_int16(
    path: Path,
    amplitude: float,
    conjugate: bool,
    iq_swap: bool,
    sample_rate: int,
    baseband_shift_hz: float,
) -> np.ndarray:
    raw = np.fromfile(path, dtype=np.int16)
    if raw.size % 2:
        raise ValueError("IQ int16 file has an odd number of int16 values")
    iq = raw.astype(np.float32).reshape(-1, 2)
    wave = (iq[:, 0] + 1j * iq[:, 1]).astype(np.complex64) / 32768.0
    if conjugate:
        wave = np.conjugate(wave)
    if iq_swap:
        wave = (wave.imag + 1j * wave.real).astype(np.complex64)
    if baseband_shift_hz:
        n = np.arange(wave.size, dtype=np.float32)
        shift = np.exp(1j * 2.0 * np.pi * baseband_shift_hz * n / float(sample_rate)).astype(np.complex64)
        wave = (wave * shift).astype(np.complex64)
    peak = np.max(np.abs(wave))
    if peak > 0:
        wave = wave / peak * amplitude
    wave = wave * AD936X_DAC_SCALE
    return wave.astype(np.complex64)


def load_iq_int16_raw(path: Path, ctrl_shift_slots: int) -> np.ndarray:
    # 原样发送：不归一化、不缩放，保住 I 路低 4 位里的开关控制位（见 implementation/ble_zigbee）。
    # ctrl_shift_slots：把控制位流（每样本 4 位，bit3 最先输出）整体循环平移，激励不动，
    # 用于在板上扫激励与开关之间的对齐偏移，不必重新上传波形。
    raw = np.fromfile(path, dtype=np.int16).astype(np.int32)
    if raw.size % 2:
        raise ValueError("IQ int16 file has an odd number of int16 values")
    i = raw[0::2]
    q = raw[1::2]
    if ctrl_shift_slots and ctrl_shift_slots % 4 == 0:
        # 整样本平移（4 slot = 1 样本）：与逐位平移结果完全相同，但不用把每一位展开成 int64
        # （23 MB 缓冲逐位展开要约 400 MB，板子会用满 swap、卡死，2026-11-16）
        nib = np.roll(i & 0xF, ctrl_shift_slots // 4)
        i = (i & ~0xF) | nib
    elif ctrl_shift_slots:
        nib = (i & 0xF).astype(np.uint8)
        bits = ((nib[:, None] >> np.array([3, 2, 1, 0], dtype=np.uint8)) & 1).reshape(-1)
        bits = np.roll(bits, ctrl_shift_slots)
        nib = (bits.reshape(-1, 4) * np.array([8, 4, 2, 1], dtype=np.uint8)).sum(axis=1, dtype=np.int32)
        i = (i & ~0xF) | nib
    return (i.astype(np.float32) + 1j * q.astype(np.float32)).astype(np.complex64)


def decimate_fir(x: np.ndarray, factor: int) -> np.ndarray:
    # 板上抽取：加窗 sinc 低通（截止在新奈奎斯特的 80%）后取样，减少串口回传量
    taps = 16 * factor + 1
    n = np.arange(taps) - (taps - 1) / 2
    h = np.sinc(0.8 * n / factor) * np.hamming(taps)
    h /= h.sum()
    y = np.convolve(x, h.astype(np.float32), mode="same")
    return y[::factor].astype(np.complex64)


def write_complex64_interleaved(path: Path, x: np.ndarray) -> None:
    out = np.empty(x.size * 2, dtype=np.float32)
    out[0::2] = np.real(x).astype(np.float32)
    out[1::2] = np.imag(x).astype(np.float32)
    out.tofile(path)


def set_rf_port(sdr, output: bool, port: str) -> None:
    sdr._set_iio_attr("voltage0", "rf_port_select", output, port)
    actual = sdr._get_iio_attr_str("voltage0", "rf_port_select", output)
    side = "tx" if output else "rx"
    print(f"{side}_rf_port_actual={actual}", flush=True)
    if actual != port:
        raise RuntimeError(f"{side} rf_port_select is {actual}, wanted {port}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--uri", default="local:")
    parser.add_argument("--iq", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--center-freq", type=int, default=2_402_000_000)
    parser.add_argument("--tx-lo-offset-hz", type=float, default=0.0)
    parser.add_argument("--rx-lo-offset-hz", type=float, default=0.0)
    parser.add_argument("--baseband-shift-hz", type=float, default=0.0)
    parser.add_argument("--sample-rate", type=int, default=4_000_000)
    parser.add_argument("--rf-bandwidth", type=int, default=2_000_000)
    parser.add_argument("--tx-rf-bandwidth", type=int, default=0, help="override --rf-bandwidth for TX only")
    parser.add_argument("--rx-rf-bandwidth", type=int, default=0, help="override --rf-bandwidth for RX only")
    parser.add_argument("--tx-gain", type=float, default=-35.0)
    parser.add_argument("--rx-gain", type=float, default=25.0)
    parser.add_argument("--tx-port", choices=["A", "B"], default="A")
    parser.add_argument("--rx-port", default="B_BALANCED")
    parser.add_argument("--amplitude", type=float, default=0.35)
    parser.add_argument("--rx-buffer-size", type=int, default=262144)
    parser.add_argument("--chunks", type=int, default=8)
    parser.add_argument("--conjugate", action="store_true")
    parser.add_argument("--iq-swap", action="store_true")
    parser.add_argument("--rx-only", action="store_true")
    parser.add_argument("--raw", action="store_true", help="send int16 file as-is (keeps control bits)")
    parser.add_argument("--ctrl-shift-slots", type=int, default=0)
    parser.add_argument("--idle-samples", type=int, default=0,
                        help="raw mode: append this many zero samples (e.g. pad a beacon to a 102.4 ms interval on the board)")
    parser.add_argument("--decim", type=int, default=1, help="decimate RX capture on board before saving")
    parser.add_argument("--rx-delay-s", type=float, default=0.0,
                        help="2026-11-29: wait this long after TX_ON before the RX capture (e.g. until a trigger source is enabled)")
    parser.add_argument("--rx-off-hold", action="store_true", help="destroy the RX buffer before the TX hold")
    parser.add_argument("--tx-hold-s", type=float, default=0.0,
                        help="keep TX running this long after the capture (e.g. to measure the control pins with a meter)")
    args = parser.parse_args()

    if args.raw:
        wave = load_iq_int16_raw(args.iq, args.ctrl_shift_slots)
        if args.idle_samples > 0:
            # 空闲段激励为 0，控制位填 1111（开关保持导通）：控制位比激励早约 1-2 µs，
            # 若空闲段开关断开，会把前一个帧最后 1-2 µs 切掉（实测 beacon 最后两比特错、FCS 失败）
            idle = np.full(args.idle_samples, 15 + 0j, dtype=np.complex64)
            wave = np.concatenate([wave, idle])
        print(f"raw_int16=True ctrl_shift_slots={args.ctrl_shift_slots} idle_samples={args.idle_samples}", flush=True)
    else:
        wave = load_iq_int16(
            args.iq,
            args.amplitude,
            args.conjugate,
            args.iq_swap,
            args.sample_rate,
            args.baseband_shift_hz,
        )
    tx_lo = int(args.center_freq + args.tx_lo_offset_hz)
    rx_lo = int(args.center_freq + args.rx_lo_offset_hz)

    print("Starting AD9364 TX IQ + RX capture", flush=True)
    print(f"iq={args.iq}", flush=True)
    print(f"out={args.out}", flush=True)
    print(f"center_freq_hz={args.center_freq}", flush=True)
    print(f"tx_lo_hz={tx_lo}", flush=True)
    print(f"rx_lo_hz={rx_lo}", flush=True)
    print(f"tx_lo_offset_hz={args.tx_lo_offset_hz}", flush=True)
    print(f"rx_lo_offset_hz={args.rx_lo_offset_hz}", flush=True)
    print(f"baseband_shift_hz={args.baseband_shift_hz}", flush=True)
    print(f"sample_rate_hz={args.sample_rate}", flush=True)
    print(f"tx_rf_bandwidth_hz={args.tx_rf_bandwidth or args.rf_bandwidth}", flush=True)
    print(f"rx_rf_bandwidth_hz={args.rx_rf_bandwidth or args.rf_bandwidth}", flush=True)
    print(f"tx_port={args.tx_port}", flush=True)
    print(f"rx_port={args.rx_port}", flush=True)
    print(f"tx_gain_db={args.tx_gain}", flush=True)
    print(f"rx_gain_db={args.rx_gain}", flush=True)
    print(f"amplitude_fullscale={args.amplitude}", flush=True)
    print(f"dac_peak_target={args.amplitude * AD936X_DAC_SCALE:.1f}", flush=True)
    print(f"wave_samples={wave.size}", flush=True)
    print(f"rx_buffer_size={args.rx_buffer_size}", flush=True)
    print(f"chunks={args.chunks}", flush=True)
    print(f"conjugate={args.conjugate}", flush=True)
    print(f"iq_swap={args.iq_swap}", flush=True)
    print(f"rx_only={args.rx_only}", flush=True)

    sdr = adi.ad9364(uri=args.uri)
    sdr.tx_enabled_channels = [0]
    sdr.rx_enabled_channels = [0]
    sdr.sample_rate = args.sample_rate
    sdr.tx_lo = tx_lo
    sdr.rx_lo = rx_lo
    # WiFi -> BLE: TX must pass the 22 MHz 802.11b excitation, RX only needs the 2 MHz BLE channel
    sdr.tx_rf_bandwidth = args.tx_rf_bandwidth or args.rf_bandwidth
    sdr.rx_rf_bandwidth = args.rx_rf_bandwidth or args.rf_bandwidth
    sdr.tx_hardwaregain_chan0 = args.tx_gain
    sdr.gain_control_mode_chan0 = "manual"
    sdr.rx_hardwaregain_chan0 = args.rx_gain
    # pyadi-iio 0.0.19 的 ad9364 类没有 tx/rx_rf_port_select 属性，
    # 直接赋值只会新建一个 Python 变量、静默无效（端口一直停在默认 A）。
    # 所以直接写 ad9361-phy 的 rf_port_select，并读回校验。
    set_rf_port(sdr, True, args.tx_port)
    set_rf_port(sdr, False, args.rx_port)
    sdr.rx_buffer_size = args.rx_buffer_size
    sdr.tx_cyclic_buffer = True
    print(f"sample_rate_actual={sdr.sample_rate} tx_bw_actual={sdr.tx_rf_bandwidth} rx_bw_actual={sdr.rx_rf_bandwidth}", flush=True)

    captures = []
    tx_started = False
    try:
        if args.rx_only:
            print("TX_SKIPPED_RX_ONLY", flush=True)
        else:
            sdr.tx(wave)
            tx_started = True
            print("TX_ON", flush=True)
            time.sleep(0.2)
            if args.rx_delay_s > 0:
                time.sleep(args.rx_delay_s)
                print(f"RX_DELAY_DONE {args.rx_delay_s:.1f} s", flush=True)
        for idx in range(args.chunks):
            rx = np.asarray(sdr.rx(), dtype=np.complex64)
            captures.append(rx)
            rms = float(np.sqrt(np.mean(np.abs(rx) ** 2)))
            print(f"RX_CHUNK {idx + 1}/{args.chunks} rms={rms:.5g}", flush=True)
        if tx_started and args.tx_hold_s > 0:
            if args.rx_off_hold:
                # 2026-11-05: stop the RX DMA during the hold (test of a 5 ms periodic disturbance of the transmission)
                try:
                    sdr.rx_destroy_buffer()
                    print("RX_BUFFER_DESTROYED", flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f"RX_DESTROY_FAILED {e}", flush=True)
            print(f"TX_HOLD {args.tx_hold_s:.0f} s", flush=True)
            time.sleep(args.tx_hold_s)
    finally:
        if tx_started:
            sdr.tx_destroy_buffer()
            print("TX_OFF", flush=True)

    rx_all = np.concatenate(captures)
    if args.decim > 1:
        rx_all = decimate_fir(rx_all, args.decim)
        print(f"RX_DECIMATED factor={args.decim} samples={rx_all.size}", flush=True)
    write_complex64_interleaved(args.out, rx_all)
    print(f"RX_CAPTURE_DONE samples={rx_all.size} bytes={args.out.stat().st_size}", flush=True)


if __name__ == "__main__":
    main()
