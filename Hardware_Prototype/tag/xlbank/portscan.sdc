# 20 MHz board oscillator.
create_clock -name {osc_in} -period 50.000 -waveform {0 25.000} [get_ports {osc_in}]

