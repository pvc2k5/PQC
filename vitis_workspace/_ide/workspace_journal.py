# 2026-12-01T11:18:36.297787500
import vitis

client = vitis.create_client()
client.set_workspace(path="vitis_workspace")

platform = client.create_platform_component(name = "mlkem_platform",hw_design = "$COMPONENT_LOCATION/../../vitis/mlkem_keygen_uart.xsa",os = "standalone",cpu = "ps7_cortexa9_0",domain_name = "standalone_ps7_cortexa9_0",compiler = "gcc")

platform = client.get_component(name="mlkem_platform")
status = platform.build()

comp = client.create_app_component(name="mlkem_ps",platform = "$COMPONENT_LOCATION/../mlkem_platform/export/mlkem_platform/mlkem_platform.xpfm",domain = "standalone_ps7_cortexa9_0")

