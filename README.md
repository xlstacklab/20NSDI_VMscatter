<a name="english-readme"></a>

# VMscatter: MATLAB Simulations and Hardware Prototype

Language: [English](#english-readme) | [中文](#chinese-readme)

[![VMscatter live demo](media/demo_teaser.gif)](https://xlstacklab.github.io/demo/vmscatter/)

**Live over-the-air demo: [watch the 4.5-minute video](https://xlstacklab.github.io/demo/vmscatter/).**
VMscatter runs a space-time code on the tag's RF switches and works in arbitrary
MIMO configurations. The demo runs 1 × 4 × 4: an ESP32 sends 802.11g Wi-Fi, the
tag reflects it through four antennas, and four receive antennas decode the tag's
data in real time, 18 million bits with 0 bit errors.

This repository contains the code for the NSDI 2020 paper
**VMscatter: A Versatile MIMO Backscatter**. The MATLAB simulations show the
decoding principle first, then run VMscatter inside an IEEE 802.11n HT
packet-level simulation in the 2 × 2 × 2 and 2 × 4 × 4 configurations. The
hardware prototype runs the space-time code over the air: an FPGA tag, a
commodity Wi-Fi source, and a live receiver in Python.

> Xin Liu, Zicheng Chi, Wei Wang, Yao Yao, and Ting Zhu.
> [VMscatter: A Versatile MIMO Backscatter](https://www.usenix.org/conference/nsdi20/presentation/liu-xin).
> 17th USENIX Symposium on Networked Systems Design and Implementation, 2020.

## Repository layout

| Folder | Purpose | Main scripts |
| --- | --- | --- |
| `Proof-of-Concept_Simulation` | Decoding principle only, without the 802.11n protocol stack. | `run_poc_simulation.m` |
| `802.11nHT` | Packet-level IEEE 802.11n HT simulation (2 × 2 × 2 and 2 × 4 × 4, low-BER and high-throughput modes). Run it from the repository root. | `run_quick_demo.m`, `run_full_evaluation.m`, `run_high_throughput_evaluation.m` |
| `tests` | Public regression tests. | `run_all_tests.m` |
| `Circuit` | Tag circuit board: schematic, PCB, Gerber files, parts list. | `vmscatter.pdf` |
| `Hardware_Prototype` | Over-the-air prototype: tag Verilog with the space-time code, ESP32 Wi-Fi source, live receiver with maximum-likelihood decoding, live demo page. See its [README](Hardware_Prototype/README.md). | `receiver/ortho_rx.py`, `receiver/ortho_live.py`, `tag/orthocp/portscan.v` |
| `media` | Demo video, English captions, poster, teaser. | `demo.mp4` |

## Requirements

MATLAB simulations:

- MATLAB R2024b
- WLAN Toolbox
- Communications Toolbox
- Signal Processing Toolbox

The release uses the official MathWorks WLAN APIs. It does not include or
modify copies of MathWorks functions.

Hardware prototype: Python 3 with numpy and scipy (`ortho_checks.py` needs
nothing else); for the radios, Ubuntu with UHD 4.x, `python3-uhd` and
`pyserial`; for the tag, Libero SoC 11.x and FlashPro.

## Quick start

From the repository root:

```matlab
result = run_quick_demo;
```

This short run checks installation and the complete modulation, channel,
estimation, and decoding path. Its BER sample size is deliberately small and
must not be used as a publication result.

For the full 2--10 dB evaluation:

```matlab
result = run_full_evaluation;
```

To reproduce the paper's high-throughput mode:

```matlab
report = run_high_throughput_evaluation;
```

Generated CSV, MAT, FIG, and PNG files are written to `results/`. That
directory is created locally and is not tracked by Git.

To inspect the decoding principle without the complete HT PHY:

```matlab
cd Proof-of-Concept_Simulation
report = run_poc_simulation;
```

The public PoC entry runs 1,000 codewords by default. The extended regression
suite audits 10,000 codewords.

### Why the proof-of-concept decoder is solvable

The PoC is a **reference-aided similarity-transform identification**
problem. After the ordinary WiFi channel is removed using the all-one tag
state, the effective tag channel is

```text
G(d) = inv(H_R) * D(d) * H_R
D(d) = diag(d_1, ..., d_K)
```

This is not the generic equation `Y = A * X * A`. It is a similarity transform,
equivalently the homogeneous Sylvester/intertwining equation

```text
D(d) * H_R = H_R * G(d)
```

For the 2-tag PoC, the explicit reference is
`D_ref = diag(-1, 1)`. Its distinct eigenvalues identify
the two channel directions. The original Efficient decoder solves this
relation in closed form by fixing one representative of the otherwise
non-unique channel matrix.

The physical `H_R` need not be recovered uniquely. If `C` is any
invertible diagonal matrix, `C * H_R` is an equally valid solution because
`C` commutes with every diagonal tag matrix. This ambiguity cancels during
decoding:

```text
(C * H_R) * G(d) * inv(C * H_R)
    = C * D(d) * inv(C)
    = D(d)
```

Thus the channel can have infinitely many equivalent representations while
the diagonal tag state, and therefore the transmitted bits, remains
recoverable. The main conditions are:

- `H_R` is invertible and reasonably conditioned;
- the reference states distinguish the tag dimensions;
- for `K` tag dimensions, the baseline plus explicit-reference state
  matrix has rank `K`;
- the channel stays approximately constant during reference and data.

Full rank alone is not enough for a single reference operator: the identity
matrix is full rank but its repeated eigenvalues reveal no channel
directions. Distinguishable reference signatures are the key. The
packet-level HT implementation generalizes this principle by estimating
basis operators with joint weighted least squares and applying codebook
maximum-likelihood detection.

Run the public regression suite with:

```matlab
addpath tests
reports = run_all_tests('Full', false); % quick
reports = run_all_tests('Full', true);  % extended noiseless validation
```

## Simulation structure

VMscatter uses the notation `M x K x N`:

- `M`: WiFi transmit antennas/streams;
- `K`: VMscatter tag antennas;
- `N`: receiver antennas.

The release compares:

- **2x2x2**: 2 WiFi transmit streams, 2 tag antennas, 2 receive antennas;
- **2x4x4**: 2 WiFi transmit streams, 4 tag antennas, 4 receive antennas.

Both architectures carry 256 tag bits in 256 HT-Data OFDM symbols per packet:
2x2x2 uses 128 two-bit codewords, while 2x4x4 uses 64 four-bit recursive-STC
codewords. This keeps the data-symbol time and tag information bits equal.
No tag FEC, repeated data bits, favorable-channel selection, or extra
per-bit reflection energy is used.

## Low-BER and high-throughput modes

The receiver follows Eqn. 16 in the paper:

- **LowBER (`T=1`)** jointly detects adjacent coded symbols and then applies
  recursive space-time decoding. It carries one tag bit per OFDM symbol.
- **HighThroughput (`T=0`)** detects each tag time slot independently. The
  prototype holds one tag state for two 4-microsecond HT OFDM symbols, so one
  tag slot lasts 8 microseconds. A 2-tag slot carries two bits; a 4-tag slot
  carries four.

For the documented two-antenna mapping in Fig. 4, information bits `[a b]`
produce tag states

```text
[ exp(j*pi*(a+b)),  exp(j*pi*a) ]
```

For four tag antennas, this simulator applies the same documented mapping to
two independent antenna pairs. This is a bijective 4-bit-to-4-state pairwise
extension; the paper reports the four-antenna throughput result but does not
write a separate four-antenna high-throughput mapping matrix.

With an 8-microsecond tag slot, the ideal raw tag rates are:

| Mode | 2x2x2 | 2x4x4 |
|---|---:|---:|
| HighThroughput | 250 kbps | 500 kbps |

For reference, the corresponding one-tag rate is 125 kbps. Both
high-throughput architectures occupy 256 HT data symbols (128 tag slots) per
packet, so 2x2x2 carries 256 tag bits and 2x4x4 carries 512 tag bits before
errors and reference overhead. Net goodput is reported separately.

## Reference design and channel estimation

During the HT-LTF, the tag uses the all-ones state. Conventional WiFi channel
estimation and equalization therefore provide the baseline operator

```text
G(1) = I
```

For `K` tag antennas, only `K-1` additional states are transmitted. The
design must satisfy

```text
rank([1, d_1, ..., d_{K-1}]) = K
```

The three evaluation profiles are:

| Profile | 2x2x2 explicit reference symbols | 2x4x4 explicit reference symbols |
|---|---:|---:|
| Minimal | 1 | 3 |
| Default (recommended) | 2 | 6 |
| Robust | 4 | 12 |

Repeated observations of each state are combined by weighted joint
least-squares. One reference block is reused by all codewords in the packet,
so its overhead is amortized over the data field.

## Why antenna-domain alignment matters

In IEEE 802.11n HT, cyclic shifts and spatial mapping transform spatial-stream
symbols before transmission. The tag modulates the **physical antenna-domain**
waveform, but the standard receiver initially returns equalized
**spatial-stream-domain** symbols. Directly combining these two coordinate
systems produces an inconsistent VMscatter channel estimate.

The helper functions in `802.11nHT/` extract the transmitted HT-Data tones
after cyclic shift/spatial mapping and apply the same transformation to the
equalized receive streams. VMscatter channel estimation and ML decoding then
operate consistently in the antenna domain.

For every candidate tag codeword, the decoder accumulates a reliability-
weighted Euclidean distance over all 52 HT20 data subcarriers and all coded
OFDM symbols. Reported zero-error points use a 95% confidence upper bound
rather than claiming an exact BER of zero.

## Reproduced reliability result

In the full fixed-seed 2--10 dB run:

- all three reference profiles produced lower 2x4x4 BER at 7 of 9 SNR points;
- Minimal and Default had five consecutive SNR points whose 2x4x4 95%
  confidence upper bound was below the 2x2x2 lower bound, and passed the
  predefined reliability criterion;
- Robust showed the same overall 7-of-9 trend but only two consecutive
  strictly separated confidence intervals, so it did not pass that stricter
  criterion.

Thus the simulation supports a system-level reliability advantage for 2x4x4,
but it does **not** claim that 2x4x4 is statistically better at every SNR
point or for every reference setting.

Error rates are fractions: `1.0 = 100%`, `0.01 = 1%`, and `0.0025 = 0.25%`.

## Hardware prototype

ESP32-S3 (802.11g, 6 Mb/s, channel 6, one antenna) -> tag (IGLOO nano FPGA,
four RF switches and antennas, phase 0 or π per antenna in every 4 µs OFDM
symbol, copy on channel 2) -> USRP X300 + USRP B210 (four receive channels).
A ZedBoard energy detector starts the tag on every packet. This is the
1 × 4 × 4 configuration.

The tag sends every four bits in four slots with a full-rate real orthogonal
space-time code, so every bit leaves through every tag antenna. The receiver
fits the tag channels on every subcarrier from known reference slots, picks
the nearest of the 16 codewords over all subcarriers and receive antennas
(maximum likelihood), and checks the CRC of every 48-bit block.

Measured over the air on 2026-12-16, 66 minutes:

| Tag rate | Frames decoded | Blocks with valid CRC | Bits checked | Bit errors |
| --- | ---: | ---: | ---: | ---: |
| 187.5 kb/s coded, 125 kb/s data | 54,087 of 59,583 | 378,609 of 378,609 | 18,173,232 | 0 |

Setup, the space-time code, the decoder, the demo page and how to run them:
[Hardware_Prototype/README.md](Hardware_Prototype/README.md).

## License

This repository is released under the MIT License. See [LICENSE](LICENSE).

## Citation

```bibtex
@inproceedings {vmscatter,
	author = {Xin Liu and Zicheng Chi and Wei Wang and Yao Yao and Ting Zhu},
	title = {{VMscatter}: A Versatile {MIMO} Backscatter },
	booktitle = {17th USENIX Symposium on Networked Systems Design and Implementation (NSDI 20)},
	year = {2020},
	isbn = {978-1-939133-13-7},
	address = {Santa Clara, CA},
	pages = {895--909},
	url = {https://www.usenix.org/conference/nsdi20/presentation/liu-xin},
	publisher = {USENIX Association},
	month = feb
}
```

---

<a name="chinese-readme"></a>

# VMscatter：MATLAB 仿真与硬件原型

语言： [English](#english-readme) | [中文](#chinese-readme)

**空中实时演示：[观看 4 分半视频](https://xlstacklab.github.io/demo/vmscatter/)。**
VMscatter 在标签的射频开关上做空时编码，适用于任意 MIMO 配置。演示用的是 1 × 4 × 4：
ESP32 发 802.11g Wi-Fi，标签用四根天线反射，四根接收天线实时解出标签数据，
1800 万比特 0 个错。

这个仓库包含 NSDI 2020 论文 **VMscatter: A Versatile MIMO Backscatter** 的代码。
MATLAB 仿真先讲清解码原理，再把 VMscatter 放进 IEEE 802.11n HT 的 packet-level
仿真里，比较 2 × 2 × 2 和 2 × 4 × 4 两种配置。硬件原型在空中跑空时编码：FPGA 标签、
商用 Wi-Fi 芯片做源、Python 写的实时接收端。

> Xin Liu, Zicheng Chi, Wei Wang, Yao Yao, and Ting Zhu.
> [VMscatter: A Versatile MIMO Backscatter](https://www.usenix.org/conference/nsdi20/presentation/liu-xin).
> 17th USENIX Symposium on Networked Systems Design and Implementation, 2020.

## 仓库结构

| 文件夹 | 作用 | 主脚本 |
| --- | --- | --- |
| `Proof-of-Concept_Simulation` | 只讲解码原理，不用 802.11n 协议栈。 | `run_poc_simulation.m` |
| `802.11nHT` | IEEE 802.11n HT packet-level 仿真（2 × 2 × 2 和 2 × 4 × 4，Low-BER 和 High-Throughput 两种模式），从仓库根目录运行。 | `run_quick_demo.m`、`run_full_evaluation.m`、`run_high_throughput_evaluation.m` |
| `tests` | 公开回归测试。 | `run_all_tests.m` |
| `Circuit` | 标签电路板：原理图、PCB、Gerber 文件、元件清单。 | `vmscatter.pdf` |
| `Hardware_Prototype` | 空中实测原型：带空时编码的标签 Verilog、ESP32 Wi-Fi 源、最大似然解码的实时接收端、实时演示页面。见其 [README](Hardware_Prototype/README.md#chinese)。 | `receiver/ortho_rx.py`、`receiver/ortho_live.py`、`tag/orthocp/portscan.v` |
| `media` | 演示视频、英文字幕、海报、动图。 | `demo.mp4` |

## 环境与运行

需要MATLAB R2024b、WLAN Toolbox、Communications Toolbox和Signal
Processing Toolbox。本代码只调用MathWorks官方WLAN函数，不包含也不修改
MATLAB内部函数副本。

硬件原型：Python 3，numpy、scipy（`ortho_checks.py` 只需要这些）；接射频还需要 Ubuntu、
UHD 4.x、`python3-uhd` 和 `pyserial`；标签需要 Libero SoC 11.x 和 FlashPro。

在仓库根目录运行：

```matlab
result = run_quick_demo;
```

这是快速安装和数据流检查，统计量较小，不能作为正式BER结论。正式复现实验：

```matlab
result = run_full_evaluation;
```

正式实验扫描2--10 dB，结果写入本地`results/`。

运行论文中的High-Throughput Mode：

```matlab
report = run_high_throughput_evaluation;
```

原理解码仿真：

```matlab
cd Proof-of-Concept_Simulation
report = run_poc_simulation;
```

公开PoC入口默认运行1,000个codewords；扩展测试套件使用10,000个codewords。

### PoC为什么可解：参考辅助的相似变换辨识

PoC的核心不是一般形式的 `Y = A * X * A`，而是相似变换问题。利用tag全为
`+1`时的baseline消去普通WiFi信道后，可以得到

```text
G(d) = inv(H_R) * D(d) * H_R
D(d) = diag(d_1, ..., d_K)
```

它也可以写成齐次Sylvester（intertwining）方程：

```text
D(d) * H_R = H_R * G(d)
```

在2-tag PoC中，显式reference为
`D_ref = diag(-1, 1)`。两个不同的特征值可以区分
两条信道方向。原始Efficient解码器没有直接调用特征值分解，而是固定
一组归一化条件，用闭式公式选取一个等价的信道矩阵。

这里最容易被误解、也最关键的一点是：我们不需要唯一恢复真实的
`H_R`。对任意可逆对角矩阵`C`，`C * H_R`都是等价解，因为`C`
与所有对角tag状态矩阵可交换。这个不确定性会在解码时完全抵消：

```text
(C * H_R) * G(d) * inv(C * H_R)
    = C * D(d) * inv(C)
    = D(d)
```

因此，物理信道可以有无穷多个等价表示，但tag的对角状态以及对应bits
仍然可以恢复。成立条件包括：

- `H_R`可逆且条件数不能过差；
- reference states能够区分各个tag维度；
- 对`K`个tag维度，baseline与显式reference组成的状态矩阵必须满秩
  `K`；
- reference和data期间信道近似不变。

需要特别注意：单个reference operator“满秩”本身并不够。例如单位矩阵
虽然满秩，却因为特征值重复而不能暴露信道方向；真正关键的是reference
签名具有足够的可辨识性。packet-level HT实现把同一个原理推广为联合
加权最小二乘的basis-operator估计，再使用码本ML完成判决。

运行公开测试套件：

```matlab
addpath tests
reports = run_all_tests('Full', false); % 快速测试
reports = run_all_tests('Full', true);  % 扩展无噪声验证
```

## 仿真结构

`M x K x N`分别表示WiFi发送天线/stream数、tag天线数和接收天线数。
本代码比较：

- **2x2x2**：2个WiFi发送stream、2根tag天线、2根接收天线；
- **2x4x4**：2个WiFi发送stream、4根tag天线、4根接收天线。

在Low-BER比较中，两种架构每个packet均发送256个tag bits，占用256个
HT-Data OFDM symbols。2x2x2使用128个2-bit codewords；2x4x4使用64个
4-bit recursive-STC codewords。仿真不增加tag FEC、不重复data bits、不增加
每bit反射能量，也不筛选有利信道。

## Low-BER与High-Throughput模式

接收端遵循论文式(16)：

- **LowBER (`T=1`)**：联合相邻coded symbols并进行recursive space-time decoding，
  每个OFDM symbol承载1个tag bit。
- **HighThroughput (`T=0`)**：每个tag time slot独立判决。原型中一个tag state保持
  两个4微秒HT OFDM symbols，因此一个tag slot为8微秒。2-tag slot承载2 bit；
  4-tag slot承载4 bit。

对于论文Figure 4中明确给出的2-tag映射，输入bits `[a b]`映射为

```text
[ exp(j*pi*(a+b)),  exp(j*pi*a) ]
```

对于4根tag天线，代码把同一个2-tag映射分别应用到两组天线对上。这是一个
4-bit到4个tag状态的双射pairwise extension；论文展示了4-tag throughput结果，
但没有单独写出4-tag high-throughput映射矩阵。

8微秒tag slot对应的理想raw tag rate为：

| 模式 | 2x2x2 | 2x4x4 |
|---|---:|---:|
| HighThroughput | 250 kbps | 500 kbps |

作为参考，1-tag速率约为125 kbps。High-Throughput仿真中，222和244均占用
256个HT data symbols，也就是128个tag slots，分别承载256和512个tag bits。
实际net goodput会另外计入reference overhead和误码。

## Reference设计与信道估计

HT-LTF期间tag使用全一状态。常规WiFi信道估计和均衡因此提供baseline operator：

```text
G(1) = I
```

对于`K`根tag天线，只需额外发送`K-1`种状态，并满足

```text
rank([1, d_1, ..., d_{K-1}]) = K
```

三种评估配置为：

| 配置 | 222显式reference symbols | 244显式reference symbols |
|---|---:|---:|
| Minimal | 1 | 3 |
| Default（推荐） | 2 | 6 |
| Robust | 4 | 12 |

相同状态的重复观测通过带可靠度权重的联合最小二乘合并。一个packet只估计一次
reference block，后续大量codewords共享该估计，因此reference开销可以摊薄。

## 为什么必须做antenna-domain对齐

802.11n在发射前会对spatial streams进行cyclic shift和spatial mapping。tag实际
调制的是物理天线域波形，而标准接收机最初输出的是均衡后的spatial-stream域
symbol。若直接混合两种坐标系，VMscatter信道估计将不一致。

`802.11nHT/`中的helper会提取完成cyclic shift/spatial mapping后的HT-Data
子载波，并在接收端对equalized streams执行相同坐标变换。之后，channel
estimation和ML解码统一在antenna domain进行。

对于每个候选tag codeword，解码器会跨全部52个HT20 data subcarriers和全部
coded OFDM symbols累计带可靠度权重的欧氏距离。报告零错误点时使用95%置信
上界，而不是声称真实BER严格等于零。

## 完整仿真结论

在固定随机种子、2--10 dB共9个SNR点的完整仿真中：

- 三种reference配置均有7/9个点满足244 BER低于222；
- Minimal和Default连续5个SNR点的244 BER 95%置信区间上界低于222下界，
  通过预设严格标准；
- Robust也呈现7/9总体趋势，但只有连续2个置信区间严格分离点，因此没有通过
  更严格的连续显著性标准。

严谨结论是：仿真总体支持244具有更好的系统级可靠性，但不声称所有SNR点和
所有reference配置下244都统计显著优于222。

Error rate使用小数表示：`1.0=100%`，`0.01=1%`，`0.0025=0.25%`。

## 硬件原型

ESP32-S3（802.11g，6 Mb/s，信道 6，一根天线）→ 标签（IGLOO nano FPGA，四个射频开关和
四根天线，每 4 µs 一个 OFDM 符号、每根天线相位 0 或 π，副本在信道 2）→ USRP X300 +
USRP B210（四个接收通道）。ZedBoard 的能量检测器在每个包到来时启动标签。这是 1 × 4 × 4 配置。

标签把每 4 个比特用全速率实正交空时码放在 4 个时隙里发，每个比特都经过每根标签天线。
接收端在每个子载波上用已知的参考时隙拟合标签信道，再在所有子载波和接收天线上从 16 个码字里
选最近的一个（最大似然），每个 48 比特的块校验 CRC。

2026-12-16 空中实测，66 分钟：

| 标签速率 | 解码的帧 | CRC 正确的块 | 核对的比特 | 错误比特 |
| --- | ---: | ---: | ---: | ---: |
| 编码后 187.5 kb/s，数据 125 kb/s | 59,583 帧中 54,087 帧 | 378,609 / 378,609 | 18,173,232 | 0 |

装置、空时码、解码器、演示页面和运行方法见 [Hardware_Prototype/README.md](Hardware_Prototype/README.md#chinese)。

## 许可证

本仓库使用 MIT License 发布。详见 [LICENSE](LICENSE)。

## 引用

```bibtex
@inproceedings {vmscatter,
	author = {Xin Liu and Zicheng Chi and Wei Wang and Yao Yao and Ting Zhu},
	title = {{VMscatter}: A Versatile {MIMO} Backscatter },
	booktitle = {17th USENIX Symposium on Networked Systems Design and Implementation (NSDI 20)},
	year = {2020},
	isbn = {978-1-939133-13-7},
	address = {Santa Clara, CA},
	pages = {895--909},
	url = {https://www.usenix.org/conference/nsdi20/presentation/liu-xin},
	publisher = {USENIX Association},
	month = feb
}
```
