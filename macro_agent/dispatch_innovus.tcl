# Each invocation imports the preceding stage's DEF into the same logical design.
if {[catch {
    set ref $::env(PPA_REF)
    puts "DISPATCH_NATIVE_SHA256 [lindex [exec sha256sum [file readlink /proc/self/exe]] 0]"
    setMultiCpuUsage -localCpu 2
    set init_top_cell gcd
    set init_verilog $::env(DISPATCH_DIR)/linked.v
    set init_lef_file [list $::env(DISPATCH_DIR)/tech.lef $ref/pdk/lef/sky130_fd_sc_hs_merged.lef $ref/pdk/lef/sky130_sram_1rw1r_44x64_8.lef]
    set init_mmmc_file $::env(DISPATCH_DIR)/mmmc.tcl
    set init_pwr_net VPWR
    set init_gnd_net VGND
    init_design
    defIn $::env(STAGE_INPUT)
    if {[dbGet top.name] ne "gcd" || [dbGet top.numInsts] != 66} {error "Unexpected input design"}
    switch -exact -- $::env(DISPATCH_STAGE) {
        input {defOut -netlist -routing native.def}
        macro {
            planDesign
            defOut -netlist -routing native.def
        }
        standard {
            placeDesign -noPrePlaceOpt
            defOut -netlist -routing native.def
        }
        validate {
            checkPlace > placement.rpt
            defOut -netlist -routing native.def
        }
        routing {
            setNanoRouteMode -routeWithTimingDriven false
            setNanoRouteMode -routeWithSiDriven false
            routeDesign
            defOut -netlist -routing native.def
        }
        drc {
            verify_drc -limit 1000000 -report drc.rpt
            verifyConnectivity -type regular -error 1000000 -warning 1000000 -report connectivity.rpt
        }
        analysis {
            setExtractRCMode -engine postRoute -effortLevel low
            extractRC
            setAnalysisMode -analysisType onChipVariation
            timeDesign -postRoute -outDir timing -prefix dual_sram
            timeDesign -postRoute -hold -outDir timing -prefix dual_sram
            set_default_switching_activity -input_activity 0.1 -period 2.0
            report_power -outfile power.rpt
        }
        default {error "Unknown dispatch stage"}
    }
    puts "DISPATCH_STAGE_OK $::env(DISPATCH_STAGE)"
} message opts]} {
    puts stderr "DISPATCH_FAILED $message [dict get $opts -errorinfo]"
    exit 1
}
exit 0
