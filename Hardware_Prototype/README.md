<a id="english"></a>

# VMscatter Hardware Prototype

Language: [English](#english) | [中文](#chinese)

[![VMscatter live demo](../media/demo_teaser.gif)](https://xlstacklab.github.io/demo/vmscatter/)

**[Watch the demo with narration](https://xlstacklab.github.io/demo/vmscatter/)**

A commercial Wi-Fi chip sends ordinary 802.11g packets. A backscatter tag with
four antennas reflects each packet onto another Wi-Fi channel and runs a
space-time code on its four RF switches. Four receive antennas decode the tag's
data in real time. VMscatter works in arbitrary MIMO configurations (M sender
antennas × K tag antennas × N receive antennas); this prototype is 1 × 4 × 4.

| | |
| --- | --- |
| Wi-Fi source | ESP32-S3, one antenna, 802.11g OFDM 6 Mb/s, Wi-Fi channel 6, 1500-byte probe responses every 20 ms; four known payloads in turn |
| Trigger | ZedBoard + FMCOMMS4 energy detector on channel 6 (the detector image of [20SIGCOMM_LScatter](https://github.com/xlstacklab/20SIGCOMM_LScatter)); it starts the tag on every packet |
| Tag | IGLOO nano AGLN250 FPGA, 20 MHz clock, four RF switches and four antennas; a 20 MHz square wave moves the copy to channel 2 |
| Tag phases | one phase per antenna per 4 µs OFDM symbol: 0 or π, changed inside the cyclic prefix |
| Receiver | USRP X300 (2 channels) + USRP B210 (2 channels), shared 10 MHz and PPS, all on channel 2 (2417 MHz) |
| Tag rate | 187.5 kb/s coded (48 bits per 256 µs block), 125 kb/s of tag data |

## The space-time code

The tag takes four bits a, b, c, d (bit 1 = phase π, written as -1) and sends
them over four slots (rows) and four antennas (columns):

```text
slot 1:   a   b   c   d
slot 2:  -b   a  -d   c
slot 3:  -c   d   a  -b
slot 4:  -d  -c   b   a
```

For all 16 inputs the rows are orthogonal (C Cᵀ = 4 I), so every bit leaves
through every tag antenna. This is a full-rate real orthogonal design for four
antennas; the MATLAB code in `../802.11nHT` keeps the paper's construction.

One block is 64 slots (256 µs): 16 reference slots with known signs, then 12
groups of 4 slots that carry 48 bits, four ASCII characters and a CRC16. Seven
blocks ride on one Wi-Fi packet: 336 tag bits.

## The decoder

1. Find the Wi-Fi preamble: timing, carrier offset, and the channel of every
   subcarrier from the L-LTF.
2. Divide out the known Wi-Fi symbols. The ESP32 rotates four known payloads,
   and the receiver keeps all four.
3. Take a 64-point FFT of every slot. Each B210 channel gives 52 subcarriers;
   each X300 channel, sampled at 10 MS/s, gives the 24 inner ones.
4. On every subcarrier, fit the four tag channels and a constant term to the
   reference slots by least squares.
5. For every group of four slots, try all 16 codewords on all subcarriers and
   all four receive antennas, weighted by the inverse of residual plus noise,
   and keep the nearest one (maximum likelihood).
6. Check the CRC of every block.

A frame is decoded only if it passes four tests that do not look at the tag's
data: burst length, Wi-Fi correlation ≥ 0.9, largest reference residual
< 25 dB, and reference fit ≥ 10 dB.

## What the page shows

- **Space-time code**: the four bits and the 4 × 4 matrix; light = the antenna
  reflects as it is, purple = a 180° phase flip.
- **Tag modulation**: one block, 4 antennas × 64 slots, the gold box marks the
  group shown on the left; below, what each receive antenna gets per slot.
- **4 × 4 channel**: tag antennas × receive antennas on subcarrier +2. The
  number is the gain in dB against the strongest channel (0 dB); the needle is
  the phase.
- **Maximum likelihood**: the weighted distance of each of the 16 codewords;
  the arrow marks the shortest one, the decoded four bits.
- **Tag data**: the decoded words, their bytes, and the CRC result.

## Measured on our bench

On 2026-12-16 the system ran for 66 minutes with the `xlwords` tag image
(four sets of seven 4-letter words):

| Frames sent | Frames decoded | Blocks with valid CRC | Bits checked | Bit errors |
| ---: | ---: | ---: | ---: | ---: |
| 59,583 | 54,087 | 378,609 of 378,609 | 18,173,232 | 0 |

The other 5,496 frames did not pass the four tests above. Bits are counted
against the tag's ROM, CRC bits included.

## Layout

| Path | What it is |
| --- | --- |
| `receiver/ortho_rx.py` | the receiver and decoder: preamble, Wi-Fi symbol removal, per-subcarrier fit, 16-codeword ML, CRC |
| `receiver/ortho_live.py`, `words.html`, `ortho.html` | the live demo: captures, decodes with worker processes, and serves the page on port 8086 |
| `receiver/vm_rig.py` | sets up the X300, the B210, the ESP32 and the ZedBoard detector, and records one burst |
| `receiver/esp_psdu.bin` | the ESP32's frame; the receiver rebuilds the four payloads from it |
| `receiver/audit_xlbank.py` | recounts a session log against the tag's Verilog ROM and checks every CRC |
| `receiver/ortho_checks.py` | checks the codebook (orthogonality, rank, distances); with a saved batch, replays it |
| `tag/orthocp/` | tag Verilog: the space-time code, the 20 MHz square wave, the trigger; one fixed test word |
| `tag/xlwords/`, `tag/xlbank/` | tag images with words or 28-character messages in ROM; `generate.py` writes `portscan.v` from `orthocp` |
| `tag/*/build.tcl`, `export_svf.tcl` | Libero SoC 11.x build and FlashPro SVF export |
| `esp32/vm_wifi/` | ESP32-S3 firmware for the Wi-Fi source (`VARY` turns on the four payloads) |
| `trigger/zed16d.py`, `gpio_fast.py`, `paths16b.py` | start the ZedBoard detector, read its counter, set up the ESP32 over USB serial |

## Run

Without hardware (Python 3, numpy, scipy):

```bash
cd Hardware_Prototype/receiver
python3 ortho_checks.py
```

With hardware (Ubuntu, UHD 4.x with `python3-uhd`, `pyserial`). Clone
[21NSDI_TScatter](https://github.com/xlstacklab/21NSDI_TScatter) (802.11g
receiver pieces) and [20SIGCOMM_LScatter](https://github.com/xlstacklab/20SIGCOMM_LScatter)
(ZedBoard helpers and detector image) next to this repository, or point
`TSCATTER_RX` and `LSCATTER_ZED` at their `Hardware_Prototype/receiver` and
`zed` folders.

```bash
# tag: build and export the programming file, then program the IGLOO with FlashPro
cd Hardware_Prototype
libero.exe SCRIPT:tag/xlwords/build.tcl
flashpro.exe script:tag/xlwords/export_svf.tcl

# live: page on http://<this machine>:8086
cd receiver
python3 -Bu ortho_live.py --words --log words.jsonl

# afterwards: recount the log against the tag ROM
python3 -B audit_xlbank.py words.jsonl --words
```

Set your own devices before the first run: the X300 address and B210 serial
number in `vm_rig.py`, the ESP32's USB serial name in `trigger/paths16b.py`,
and the BOOT.BIN check in `trigger/zed16d.py`. The page answers only this
machine and the SSH client's address.

## The tag

`tag/orthocp/portscan.v` runs from the board's 20 MHz oscillator, 80 clocks
per 4 µs slot. On every packet the tag:

1. waits for its trigger input to stay low for 40 clocks (2 µs); shorter
   pulses are ignored;
2. waits 310 more clocks, so that its phase changes fall inside the cyclic
   prefix of the Wi-Fi symbols;
3. drives each switch with a 20 MHz square wave, inverted for phase π;
4. sends seven blocks: 16 reference slots, then 12 coded groups, per block.

To change the words, edit `tag/xlwords/generate.py`, run it, and rebuild. The
receiver imports the same file to know the expected bits.

---

<a id="chinese"></a>

# VMscatter 硬件原型

语言：[English](#english) | [中文](#chinese)

[![VMscatter live demo](../media/demo_teaser.gif)](https://xlstacklab.github.io/demo/vmscatter/)

**[观看带讲解的演示视频](https://xlstacklab.github.io/demo/vmscatter/)**

一块商用 Wi-Fi 芯片发送普通的 802.11g 包。四天线的反向散射标签把每个包反射到另一个
Wi-Fi 信道，并在四个射频开关上做空时编码。四根接收天线实时解出标签的数据。VMscatter
适用于任意 MIMO 配置（M 根发送天线 × K 根标签天线 × N 根接收天线），这个原型是 1 × 4 × 4。

| | |
| --- | --- |
| Wi-Fi 源 | ESP32-S3，一根天线，802.11g OFDM 6 Mb/s，信道 6，每 20 ms 一个 1500 字节的 probe response，四种已知负载轮换 |
| 触发 | ZedBoard + FMCOMMS4 在信道 6 上做能量检测（用 [20SIGCOMM_LScatter](https://github.com/xlstacklab/20SIGCOMM_LScatter) 的检测器镜像），每个包触发一次标签 |
| 标签 | IGLOO nano AGLN250 FPGA，20 MHz 时钟，四个射频开关、四根天线；20 MHz 方波把副本移到信道 2 |
| 标签相位 | 每根天线每个 4 µs OFDM 符号一个相位：0 或 π，在循环前缀里切换 |
| 接收端 | USRP X300（2 路）+ USRP B210（2 路），共用 10 MHz 和 PPS，都收信道 2（2417 MHz） |
| 标签速率 | 编码后 187.5 kb/s（每 256 µs 一个块 48 比特），标签数据 125 kb/s |

## 空时码

标签每次取 4 个比特 a、b、c、d（比特 1 = 相位 π，记作 -1），用 4 个时隙（行）和 4 根天线（列）发出：

```text
时隙 1:   a   b   c   d
时隙 2:  -b   a  -d   c
时隙 3:  -c   d   a  -b
时隙 4:  -d  -c   b   a
```

16 种输入下各行都正交（C Cᵀ = 4 I），每个比特都经过标签的每一根天线。这是四天线的满速率实正交设计；
`../802.11nHT` 里的 MATLAB 代码保持论文的构造。

一个块 64 个时隙（256 µs）：先是 16 个已知符号的参考时隙，然后 12 组、每组 4 个时隙，共 48 比特，
即 4 个 ASCII 字符加 CRC16。一个 Wi-Fi 包带 7 个块，336 个标签比特。

## 解码

1. 找 Wi-Fi 前导：定时、载波偏差、用 L-LTF 估每个子载波的信道。
2. 除掉已知的 Wi-Fi 符号。ESP32 轮换四种已知负载，接收端四种都有。
3. 每个时隙做 64 点 FFT。B210 每路 52 个子载波；X300 每路 10 MS/s，取中间 24 个。
4. 在每个子载波上，用参考时隙按最小二乘拟合四个标签信道和一个常数项。
5. 每组 4 个时隙，在所有子载波、四根接收天线上试全部 16 个码字，按残差加噪声的倒数加权，取最近的（最大似然）。
6. 检查每个块的 CRC。

一帧要通过四项检查才解码，这四项都不看标签数据：突发长度、Wi-Fi 相关系数 ≥ 0.9、
参考时隙最大残差 < 25 dB、参考拟合 ≥ 10 dB。

## 页面上显示什么

- **Space-time code**：四个比特和 4 × 4 矩阵；浅色 = 天线原样反射，紫色 = 相位翻转 180°。
- **Tag modulation**：一个块，4 根天线 × 64 个时隙，金框是左边显示的那一组；下面是每根接收天线每个时隙收到的幅度。
- **4 × 4 channel**：标签天线 × 接收天线，子载波 +2。数字是相对最强信道（0 dB）的增益，指针是相位。
- **Maximum likelihood**：16 个码字各自的加权距离；箭头指最短的，就是解出的 4 个比特。
- **Tag data**：解出的词、字节和 CRC 结果。

## 实验台实测

2026-12-16 用 `xlwords` 标签镜像（四组、每组七个 4 字母词）连续跑了 66 分钟：

| 发出的帧 | 解码的帧 | CRC 正确的块 | 检查的比特 | 比特错误 |
| ---: | ---: | ---: | ---: | ---: |
| 59,583 | 54,087 | 378,609 / 378,609 | 18,173,232 | 0 |

其余 5,496 帧没有通过上面四项检查。比特按标签 ROM 逐位比对，含 CRC 比特。

## 运行

不需要硬件（Python 3、numpy、scipy）：

```bash
cd Hardware_Prototype/receiver
python3 ortho_checks.py
```

用硬件（Ubuntu，UHD 4.x 和 `python3-uhd`，`pyserial`）。把
[21NSDI_TScatter](https://github.com/xlstacklab/21NSDI_TScatter)（802.11g 接收部分）和
[20SIGCOMM_LScatter](https://github.com/xlstacklab/20SIGCOMM_LScatter)（ZedBoard 工具和检测器镜像）
克隆到本仓库旁边，或者用 `TSCATTER_RX`、`LSCATTER_ZED` 指向它们的 `Hardware_Prototype/receiver` 和 `zed` 目录。

```bash
# 标签：编译并导出编程文件，再用 FlashPro 烧到 IGLOO
cd Hardware_Prototype
libero.exe SCRIPT:tag/xlwords/build.tcl
flashpro.exe script:tag/xlwords/export_svf.tcl

# 实时：页面在 http://<本机>:8086
cd receiver
python3 -Bu ortho_live.py --words --log words.jsonl

# 跑完：按标签 ROM 重新核对日志
python3 -B audit_xlbank.py words.jsonl --words
```

第一次运行前改成你自己的设备：`vm_rig.py` 里的 X300 地址和 B210 序列号，`trigger/paths16b.py`
里 ESP32 的 USB 串口名，`trigger/zed16d.py` 里对 BOOT.BIN 的检查。页面只回应本机和 SSH 客户端的地址。

## 标签

`tag/orthocp/portscan.v` 用板上 20 MHz 晶振，每个 4 µs 时隙 80 个时钟。每来一个包，标签：

1. 等触发输入保持低电平 40 个时钟（2 µs），更短的脉冲忽略；
2. 再等 310 个时钟，让相位切换落在 Wi-Fi 符号的循环前缀里；
3. 用 20 MHz 方波驱动每个开关，相位 π 时方波取反；
4. 发 7 个块，每块 16 个参考时隙加 12 个编码组。

要换词，改 `tag/xlwords/generate.py`，运行它，再重新编译。接收端 import 同一个文件得到期望的比特。
