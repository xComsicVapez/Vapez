#pragma once

// SPI microSD — GPIOs free of camera DVP, USB, and OPI flash/PSRAM (33–37).

#define SD_SCK_GPIO   14
#define SD_MOSI_GPIO  21
#define SD_MISO_GPIO  47
#define SD_CS_GPIO    42
#define SD_CD_GPIO    41   // card detect, active low; 10k PU on PCB
