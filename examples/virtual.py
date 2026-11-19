"""Run an application against the hardware-free MC2000B counterpart."""

from thorlabs_mc2000b import Blade, VirtualMC2000B

with VirtualMC2000B() as chopper:
    chopper.connect("virtual")
    chopper.blade = Blade.MC1F30
    chopper.frequency = 125.0
    print(chopper.identity)
    print(chopper.frequency, chopper.reference_output_frequency)
