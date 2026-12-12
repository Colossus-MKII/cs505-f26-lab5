create_clock -name reference -period ${CLOCK_PERIOD}
set_input_delay 0 -clock reference [all_inputs]
set_output_delay 0 -clock reference [all_outputs]
