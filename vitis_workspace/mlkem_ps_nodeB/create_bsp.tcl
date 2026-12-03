# Tạo BSP bằng Vitis 2022.2: xsct create_bsp.tcl <xsa> <workspace>
lassign $argv xsa workspace
setws $workspace
platform create -name nodeB_platform -hw $xsa -proc ps7_cortexa9_0 -os standalone -no-boot-bsp
platform active nodeB_platform
domain active standalone_domain
bsp config stdin ps7_uart_1
bsp config stdout ps7_uart_1
platform generate
