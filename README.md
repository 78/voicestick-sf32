# VoiceStick SF32 Hardware Design

English · [简体中文](README_ZH.md)

A0 and A1 share the SiFli SF32LB52-MOD-1-N16R8 module, a PDM microphone, an RGB LED, and a TI BQ25185 single-cell Li-ion charger. Both revisions use the same main recording button, right-side cancel button, Bluetooth audio workflow, and UART for initial flashing. **A1 is the revision sent for prototyping.**

## Board revisions

| Revision and design files | Dimensions (length × width) | Controls and power |
| --- | --- | --- |
| [A0 · KiCad](a0/kicad/voicestick-sf32.kicad_pro) | PCB 58 × 25.70 mm, enclosure 62 × 29 mm | Two buttons on the left select the previous or next item. Firmware manages standby. |
| [A1 · EasyEDA Pro](a1/VoiceStick-SF32-A1-Antenna.eprj2) | PCB 50 × 30.7 mm, target enclosure 54 × 34 mm | A slide switch on the left cuts power to the module in OFF while the battery can still charge. The BMI270 supports shake-to-cancel. The USB-C SBU pins also expose the flashing UART. |

## Shared circuits and interfaces

| Function | Connections and operation |
| --- | --- |
| Recording and RGB LED | Pressing SW1 pulls PA43 low to start recording. PA32 drives the WS2812B-2020-V6 through an SN74LV1T34. Before sleep, send and latch an all-black frame, then hold PA32 low. |
| PDM microphone | The ZTS6538SE uses PA07 for its clock through 33 Ω and PA08 for data. SEL is grounded. Enable VOUT2_3V3, start PDM, and allow the microphone to settle. Stop the clock before sleep. |
| USB and flashing | Native full-speed USB uses PA35 for D+ and PA36 for D−. For initial flashing, connect a 3.3 V UART adapter's RX to TP1 (board TX, PA19), TX to TP2 (board RX, PA18), and ground to TP3. Power the board separately. |
| Charger and battery | J2 pin 1 is BAT_P and pin 2 is ground. On both revisions, R3 (18 kΩ) selects a 4.20 V charge voltage and a 500 mA input limit. R4 (3.3 kΩ) sets the nominal fast-charge current to about 91 mA. Driving PA11 high suspends charging. Once VOUT2 is on, read charge status on PA40 and fault status on PA39. Probe VOUT2 at TP4 and SYS at TP5. |

The microphone's acoustic port is on top of the package. With the enclosure assembled, check the acoustic path and the recording noise floor. Verify charge current and the temperature response of TH1 with the intended battery pack installed. [Microphone datasheet](https://atta.szlcsc.com/upload/public/pdf/source/20220826/E32BC96636C6E3E020DFE347104B08CE.pdf) · [TI BQ25185 datasheet](https://www.ti.com/lit/ds/symlink/bq25185.pdf)

## One firmware image for A0 and A1

The firmware design uses one `.bin` for both boards. On cold boot, probe for the BMI270, retain the detected revision for the current run, then configure the buttons and USB insertion wake. Verify the following behavior on the prototypes.

### Board identification on cold boot

1. Configure the shared recording button on PA43. Initially disable button interrupts on PA41 and PA42 and USB wake on PA44. Enable `VOUT2_3V3` and wait for the BMI270 supply to settle and its power-on reset to finish.
2. Configure PA41 (SCL) and PA42 (SDA) for open-drain I²C and release both lines. Enable weak pull-ups during the probe so that A0 also reads idle when its buttons are released. Either left button on A0 grounds its pin, so only drive these pins low or release them.
3. Once both lines read high, read **CHIP_ID at register `0x00`, 7-bit address `0x68`**. Bound the idle wait, the transaction time, and the retry count. Identify the board before loading the BMI270 configuration. [Bosch BMI270 datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi270-ds000.pdf)

| Probe result | Action for this boot |
| --- | --- |
| CHIP_ID is `0x24` | Select A1, apply its pin configuration, then load the BMI270 configuration and check initialization status. If initialization fails, keep the A1 GPIO settings and USB wake polarity, record the IMU fault, and disable gestures. |
| Bus is idle and the address repeatedly returns NACK | Provisionally select A0, exit I²C mode, and restore the two left buttons. An A1 power or solder fault can produce the same result. Keep the decision in RAM and probe again on the next cold boot. |
| A line stays low, a transaction times out, or another ID is returned | Leave the revision undetermined, record the reason, and keep the shared recording button available. Release the lines and retry when the button is released or the bus recovers. Keep PA44 wake disabled until the revision is resolved. |

### Button and USB wake configuration

| Function | A0 | A1 |
| --- | --- | --- |
| Front button SW1, PA43 | Active-low input with pull-up. Retain the pull-up in standby and enable falling-edge wake on WKUP19. | Same as A0. |
| PA42 and PA41 | PA42 is SW2 (previous) and PA41 is SW3 (next). Both are active-low inputs with pull-ups. For side-button wake, use falling edges on WKUP18 and WKUP17 respectively. | PA42 is SDA and PA41 is SCL. Disable button interrupts and wake on both. External 4.7 kΩ resistors pull them up to VOUT2 during operation. Before turning VOUT2 off for sleep, stop I²C and configure both as inputs with no pulls. |
| Right button SW4, PA34 | Active-high input with an external pull-down. A short press cancels. Holding it for about 10 seconds triggers a hardware reset. | Same behavior while powered. With SW5 OFF, the side-button supply is disconnected and pressing SW4 cannot start the module. |
| USB detect, PA44 / WKUP20 | Input with no internal pull. The board's divider sets the level. Unplugged is low and inserting powered USB drives it high. Enable **rising-edge** wake. | R22 is unpopulated on this build. Enable the internal pull-up. With SW5 ON, unplugged is high and Q1 pulls PA44 low on USB insertion. Enable **falling-edge** wake. With SW5 OFF, USB can charge the battery while the module stays off. |

After applying the board configuration, read PA44 once to handle a cable already present at boot, then monitor changes. Configure wake channels and pin retention for the selected sleep mode. Hibernate requires assigning PMU wake channels and verifying the button and PA44 levels in that mode. A1 can turn off VOUT2 during standby and retain the board identification. Power up and initialize the BMI270 again before using gestures. [SiFli low-power guide](https://docs.sifli.com/projects/sdk/latest/sf32lb52x/app_note/low_power.html)

**Flash the same image to both boards for acceptance testing.** On A0, boot with the left buttons released, repeat with a left button held through boot and then released, and test both buttons. On A1, verify identification and shake-to-cancel after cycling IMU power. On both revisions, test main-button wake, USB already connected at boot, and USB insertion after entering sleep on battery. On A1, also verify charge-only operation with SW5 OFF. At a production station testing known A1 boards, require both CHIP_ID `0x24` and successful initialization to catch faults that could otherwise cause an A0 fallback.

## Fabrication and assembly

| Revision | PCB dimensions | Layers and thickness | Top-side SMT |
| --- | --- | --- | --- |
| A0 | 58 × 25.70 mm | Two layers, 1.0 mm | 42 placements. Hand-solder SW1. |
| A1 | 50 × 30.7 mm | Two layers, 1.0 mm | 49 placements. Hand-solder SW1. |

Export Gerbers, drill files, the SMT BOM and the component placement file (CPL) to `out/a0/` or `out/a1/`. Keep the Gerber, drill and CPL origins aligned, and check component orientation in the fabricator's assembly preview. The SMT BOM and CPL should contain the same designators.

### A0 · KiCad 10

- Plot both copper, solder mask, paste and silkscreen layers, plus `Edge.Cuts`. Generate separate plated and non-plated Excellon drill files. Use the board origin for the Gerbers, drills and placement data.
- Export the schematic BOM with the `LCSC` field and use it as the JLCPCB part-number column. Export top-side SMD placements in millimetres, with DNP components excluded. Filter the SMT BOM to the 42 designators in the CPL. Keep SW1 in the full-board BOM for hand assembly. Exclude bare test pads TP1–TP6 from the parts order.
- The [enclosure and keycap model](a0/enclosure-29x62.step) is available as STEP. For component rendering, place optional STEP models in `a0/kicad/3dmodels/` under the filenames referenced by the KiCad footprints.

A0 uses a 250 mAh protected battery pack. J2 is a SHOUHAN 1.25-2P (C393945) with mating housing C7437163 and crimp terminals C19192974. Check harness polarity against the pin numbers before connecting it. [Connector drawing](https://atta.szlcsc.com/upload/public/pdf/source/20190521/C393945_901596BDF8E8ACEC9A1CC39C3294128D.pdf)

### A1 · EasyEDA Pro

Export Gerbers and drill files from the PCB, and use the project's supplier part numbers for the BOM. For this build, **exclude R22 and hand-soldered SW1 from both SMT files**. Retain both R22 pads on the PCB, and fit R11 and R17 (C25741, two per board). Exclude the bare TP1–TP6 test pads from the assembly files. Verify that the BOM and CPL contain the same 49 designators.

R11 pulls down RGB data and R17 pulls down charge-disable. SW4 is an XKB TS-1010B-B-A (C381061) and SW5 is an Alps SSSS811101 (C109335). Minimum trace width is 0.13 mm and minimum via drill is 0.25 mm.

## Standby power and prototype validation

Measure battery life at the battery terminals. For the A0 250 mAh pack, reserving 20% leaves 2.22 mAh per day over 90 days. With 15 minutes of recording per day and a 30 µA average for the remaining standby time, recording, encoding, transmission, and lighting together have about 1.51 mAh per day, equivalent to 6.04 mA averaged over those 15 minutes. Include transmission after button release until the device returns to standby. Recalculate for the actual A1 battery capacity.

On A1 with SW5 ON and powered USB connected, the PA44 pull-up path through Q1 draws about 0.33 mA assuming 3.3 V and a typical 10 kΩ internal pull-up. USB supplies this current when sufficient input power is available. With USB unplugged, Q1 turns off and only leakage remains in this path. If R22 is fitted for troubleshooting, adjust the sleep pull configuration to prevent backfeeding the disabled VOUT2 rail through R22. [SiFli module electrical characteristics](https://downloads.sifli.com/user%20manual/DS5203-SF32LB52-MOD-1%E6%8A%80%E6%9C%AF%E8%A7%84%E6%A0%BC%E4%B9%A6%20V0p3.pdf)

The following A1 checks are pending measurements on the prototypes.

| Item | A1 design | Prototype test and revision criteria |
| --- | --- | --- |
| Standby current and button wake | PA39/40 connect to VOUT2 through 10 kΩ resistors and PA41/42 through 4.7 kΩ resistors. All four default to internal pull-ups at reset and can backfeed the switched-off rail. SW1 grounds PA43, which defaults to a pull-down. | Before disabling VOUT2, stop I²C and PDM, set PA39–42 as inputs with no pulls, hold the PA07 clock low, and set the PA08 data input to no pull. Configure PA43 separately with a retained pull-up and falling-edge wake on WKUP19. On battery, measure mean standby current and residual voltage at TP4 relative to ground. Test button wake, USB insertion wake, returning to sleep with USB connected, and BMI270 initialization after repowering. If the chosen sleep mode cannot retain the pull-up, evaluate an external pull-up to a suitable always-on I/O rail for the next revision. [SiFli GPIO reset settings](https://downloads.sifli.com/user%20manual/UM5201-SF32LB52x-%E7%94%A8%E6%88%B7%E6%89%8B%E5%86%8C%20V0p8p5.pdf) |
| SW5 power switching and inrush | U8 was removed. Pin 1 is SYS_RAW, pin 2 is the SYS common contact, and pin 3 discharges SYS through R20 (1 kΩ). U9 switches the battery-sense and side-button supply off with SYS. C2 (10 µF) is upstream of SW5. The downstream load includes a nominal 5.0 µF of external capacitance plus the module capacitance. The Alps rating of 0.3 A at 5 V DC is for a resistive load. | With power disconnected, check continuity in both positions. Mark the enclosure ON where pins 1 and 2 connect. With a fully charged battery and with USB power, measure switch-on peak current, pulse width, and SYS droop. Recheck contact voltage drop after repeated switching. In OFF, confirm charging works and neither SW1 nor SW4 starts the module. If capacitive-load life remains uncertain before production, evaluate a higher-inrush-rated slide switch or a slew-rate-limited load switch controlled by the slider. [Alps switch specifications and capacitive-load guidance](https://tech.alpsalpine.com/e/products/detail/SSSS811101/) |
| VSYS hot-plug and low battery | R3 (18 kΩ) selects 4.20 V charging and a 500 mA input limit. With USB power, SYS is typically 4.5 V. The ±2% specification under the stated test conditions gives an upper value of 4.59 V. The module's VSYS absolute maximum is 4.7 V. The SiFli MOD-1 reference configuration lists 3.58 V for startup and 3.48 V for shutdown. | Probe across C4 near U1 with a short ground spring during USB insertion and switch-on, with and without a battery. Revise the supply before production if peaks exceed 4.7 V. Set the low-battery warning and hysteresis using measured droop during recording, Bluetooth transmission, and LED operation. Start testing at 3.55–3.60 V. The WS2812B-2020-V6 supports constant-current drive at 3.3 V. Check its actual color shift. [TI electrical characteristics](https://www.ti.com/lit/ds/symlink/bq25185.pdf) · [SiFli reference board power notes](https://github.com/OpenSiFli/SiFli-Wiki/blob/main/source/zh_CN/board/sf32lb52x/SF32LB52-DevKit-LCD.md) · [Worldsemi V6 specifications](https://www.world-semi.com/web/index.php?classid=22&id=587&lanstr=en&topclassid=19) |
| Charging and battery-free testing | With USB power alone, the BQ25185 repeatedly charges C3. STAT2 transitions can make D3 flash, and VBATS can fluctuate. When PA11 goes high to inhibit charging, the load discharges residual voltage on BAT_P. SW4 relies on the battery-sense branch for a valid high level. | Test SW4 and battery readings with a battery fitted. Separately test system power and USB enumeration on USB alone. When selecting a smaller cell, check its charging current and temperature range against R4 (3.3 kΩ, about 91 mA nominal) and the thermal coupling of TH1. Measure temperature with the enclosure assembled. [TI charge status and current settings](https://www.ti.com/lit/ds/symlink/bq25185.pdf) |
| Custom flashing UART on SBU | SBU1 / TP1 is board TX (PA19), SBU2 / TP2 is board RX (PA18), and TP3 is ground. Each signal has 100 Ω in series. U6 protects only USB D+/D−. Flipping the custom plug swaps TX and RX. When the target is off, an idle-high adapter TX can backfeed the module through the series resistor. | For initial flashing, use 3.3 V logic with fixture RX to TP1, TX to TP2, and a common ground. Keep both fixture lines high-impedance while the target is off. Apply target power and determine plug orientation before driving TX. Standard USB D+/D− serve the native USB device interface. With firmware already installed, use the sftool option `--before no_reset` with a manual power cycle. Verify the cold-boot handshake and discharge time. Before opening SBU to accessories, evaluate ESD protection on both lines, overvoltage protection against a short to 5 V, and isolation while powered off. [SiFli module checklist, item 14](https://downloads.sifli.com/user%20manual/DS5203-SF32LB52-MOD-1%E6%8A%80%E6%9C%AF%E8%A7%84%E6%A0%BC%E4%B9%A6%20V0p3.pdf#page=36) · [sftool instructions](https://github.com/OpenSiFli/sftool) |
| USB signal integrity | J1 D+/D− run through U6 to PA35/36 on U1. A1 has no footprints for 22 Ω series resistors. The SiFli reference schematic shows a direct connection. The guide calls for a good ESD ground connection and 90 Ω differential routing. | Verify enumeration, repeated hot-plugging, and sustained transfers on Windows and macOS, both directly and through a dock. If compatibility issues appear, check the fabrication stack-up, differential impedance, return paths at layer transitions, and waveforms before deciding whether to add module-side series resistor footprints. [SiFli USB reference schematic](https://raw.githubusercontent.com/OpenSiFli/SiFli-Wiki/main/source/zh_CN/hardware/assets/52xB/sf32lb52X-B-SCH-USB.png) |
| BMI270 and shake gestures | The BMI270 uses VOUT2. INT1 and INT2 are unconnected. Firmware can power and poll the IMU during recording, confirmation, or motion-control use. Shake wake is unavailable in deep sleep with VOUT2 off. | After each power-up, load the BMI270 configuration and verify initialization before testing shake-to-cancel and motion sampling. If a later revision needs shake wake, retain a low-power supply to the IMU, route an interrupt to a wake-capable GPIO, and measure the standby cost. [Bosch BMI270 datasheet](https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bmi270-ds000.pdf) |
| Antenna clearance and shorter enclosure | Both layers are free of copper directly under the antenna. In the region toward the tail, the closest trace or component copper is 1.825 mm away on the top layer and 2.205 mm on the bottom. Figure 8-5 in the module manual shows a 15 mm lateral clearance reference. | With the same phone, orientation, and distance, compare Bluetooth RSSI, packet loss, and sustained audio transfers on the bare board, in the enclosure with the battery installed, and held in the hand. If performance is inadequate, first adjust the antenna's position relative to the battery, metal parts, and tail-side copper. A 52 mm enclosure is a candidate for the next revision. Recheck antenna clearance, screw bosses, battery fit, and USB-C plug clearance before shortening it. [SiFli module antenna layout guide](https://downloads.sifli.com/user%20manual/DS5203-SF32LB52-MOD-1%E6%8A%80%E6%9C%AF%E8%A7%84%E6%A0%BC%E4%B9%A6%20V0p3.pdf) |

For the first prototypes, record **battery-only mean sleep current, USB insertion wake results, peak VSYS at U1, and SW5 inrush peak and pulse width**. Include the sample ID, firmware version, sleep mode, battery voltage, and power source. Record hard-off current separately from standby current with SW5 ON so that the next revision can distinguish circuit losses from firmware behavior.
