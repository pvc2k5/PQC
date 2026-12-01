#include "xil_printf.h"

int main(void)
{
    xil_printf("Hello World from Zynq PS!\r\n");

    while (1)
    {
        xil_printf("Hello World from Zynq PS!\r\n");
    }
}