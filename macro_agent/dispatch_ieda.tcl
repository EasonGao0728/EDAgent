if {[catch {
    set stage $::env(DISPATCH_STAGE)
    set result /work/result
    flow_init -config /work/config/flow_config.json
    db_init -config /work/config/db_default_config.json
    tech_lef_init -path /reference/pdk/lef/sky130_fd_sc_hs.tlef
    lef_init -path [list /reference/pdk/lef/sky130_fd_sc_hs_merged.lef /reference/pdk/lef/sky130_sram_1rw1r_44x64_8.lef]
    if {$stage eq "analysis"} {
        db_init -lib_path [list /work/result/sram-bit-pins.lib /reference/pdk/lib/sky130_fd_sc_hs__tt_025C_1v80.lib]
    } else {
        db_init -lib_path [glob /reference/pdk/lib/*.lib]
    }
    db_init -sdc_path /work/ieda-constraints.sdc
    def_init -path /stage-input.def
    switch -exact -- $stage {
        input {}
        macro {
            init_pl -config /work/config/pl_default_config.json
            placer_run_mp
        }
        standard {run_placer -config /work/config/pl_default_config.json}
        validate {report_db -path $result/placement.rpt}
        routing {
            init_rt -temp_directory_path $result/rt -bottom_routing_layer met1 -top_routing_layer met5 -thread_number 2
            run_rt
            destroy_rt
        }
        drc {
            run_drc -config /work/config/drc_default_config.json -path $result/drc.rpt
            exec $result/idb-connectivity /reference/pdk/lef/sky130_fd_sc_hs.tlef \
                /reference/pdk/lef/sky130_fd_sc_hs_merged.lef /reference/pdk/lef/sky130_sram_1rw1r_44x64_8.lef \
                /stage-input.def $result/connectivity.rpt > $result/connectivity.log 2>@1
        }
        analysis {
            run_sta -output $result/timing/
            set_pwr_design_workspace $result/power
            run_power -output $result/power/ -allow_default_toggle -toggle 0.1
        }
        default {error "Unknown dispatch stage"}
    }
    if {$stage in {input macro standard validate routing}} {def_save -path $result/native.def}
    puts "DISPATCH_STAGE_OK $stage"
} message]} {
    puts stderr "DISPATCH_FAILED $message"
    exit 1
}
flow_exit
