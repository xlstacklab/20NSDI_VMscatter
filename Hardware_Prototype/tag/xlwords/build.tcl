# Libero SoC 11.10 batch build:  libero.exe SCRIPT:build.tcl LOGFILE:build.log
# Device: IGLOO nano AGLN250V2, 100-pin VQFP (the tag board).
set R [file dirname [file normalize [info script]]]
set P "$R/proj"
new_project -location $P -name {portscan} -family {IGLOO} -die {AGLN250V2} -package {100 VQFP} -speed {STD} -die_voltage {1.5} -hdl {VERILOG}
create_links -hdl_source "$R/portscan.v"
create_links -sdc "$R/portscan.sdc"
create_links -pdc "$R/portscan.pdc"
set_root -module {portscan::work}
organize_tool_files -tool {SYNTHESIZE}   -file "$R/portscan.sdc" -module {portscan::work} -input_type {constraint}
organize_tool_files -tool {PLACEROUTE}   -file "$R/portscan.sdc" -file "$R/portscan.pdc" -module {portscan::work} -input_type {constraint}
organize_tool_files -tool {VERIFYTIMING} -file "$R/portscan.sdc" -module {portscan::work} -input_type {constraint}
run_tool -name {SYNTHESIZE}
run_tool -name {COMPILE}
run_tool -name {PLACEROUTE}
run_tool -name {VERIFYTIMING}
run_tool -name {GENERATEPROGRAMMINGDATA}
save_project
close_project

