# FlashPro 11.10 batch:  flashpro.exe script:export_svf.tcl console_mode:brief logfile:export_svf.log
set R [file dirname [file normalize [info script]]]
new_project -name {portscan_fp} -location "$R/flashpro" -mode {single}
set_programming_file -file "$R/proj/designer/impl1/portscan.pdb"
set_programming_action -action {PROGRAM}
export_single_svf -file "$R/svf/portscan_PROGRAM.svf"
save_project
close_project

