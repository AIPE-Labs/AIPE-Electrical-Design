"""Three-phase two-level voltage-source inverter with an inductance per phase.

``spwm``        switched ideal model with sine-triangle PWM and its closed forms (standard library only)
``stress``      AIPE-Core Component Stress from the switched model and from an executed run
``spec``, ``netlist``, ``run``  circuit specification, ngspice netlist with ideal elements, runner and summary
``crosscheck``  switched model against the executed run at stated tolerances
``control``     dq current-loop baseline on the averaged plant
"""
