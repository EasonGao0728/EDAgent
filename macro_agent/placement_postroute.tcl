# Fixed downstream analysis of one measured iEDA placement.
if {[catch {
    set ref $::env(PPA_REF)
    setMultiCpuUsage -localCpu 2
    set init_top_cell gcd
    set init_verilog [file normalize linked.v]
    # Innovus requires a CUT between the last well masterslice and the first
    # routing layer. The separator has no vias and cannot carry a signal.
    set f [open $ref/pdk/lef/sky130_fd_sc_hs.tlef]; set tech [read $f]; close $f
    set f [open tech.lef w]
    puts -nonewline $f [string map [list "\nLAYER li1\n" "\nLAYER unused_well_cut\n  TYPE CUT ;\nEND unused_well_cut\n\nLAYER li1\n"] $tech]
    close $f
    set init_lef_file [list [file normalize tech.lef] $ref/pdk/lef/sky130_fd_sc_hs_merged.lef $ref/pdk/lef/sky130_sram_1rw1r_44x64_8.lef]
    set init_mmmc_file [file normalize mmmc.tcl]
    set init_pwr_net VPWR
    set init_gnd_net VGND
    init_design
    defIn $::env(PPA_DEF)
    set f [open design.tsv w]
    foreach key {numInsts numTerms numNets} {puts $f "$key\t[dbGet top.$key]"}
    puts $f "die_area\t[dbGet top.fPlan.area]"
    close $f
    defOut imported.def
    setNanoRouteMode -routeWithTimingDriven false
    setNanoRouteMode -routeWithSiDriven false
    routeDesign
    defOut -routing routed.def
    verify_drc -limit 1000000 -report drc.rpt
    verifyConnectivity -type regular -error 1000000 -warning 1000000 -report connectivity.rpt
    setExtractRCMode -engine postRoute -effortLevel low
    extractRC
    setAnalysisMode -analysisType onChipVariation
    timeDesign -postRoute -outDir timing -prefix dual_sram
    timeDesign -postRoute -hold -outDir timing -prefix dual_sram
    set_default_switching_activity -input_activity 0.1 -period 2.0
    report_power -outfile power.rpt
    puts "PLACEMENT_DOWNSTREAM_OK"
} message opts]} {
    puts stderr "PLACEMENT_DOWNSTREAM_FAILED $message [dict get $opts -errorinfo]"
    exit 1
}
exit 0
