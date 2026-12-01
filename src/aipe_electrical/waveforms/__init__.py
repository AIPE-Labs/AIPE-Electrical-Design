"""Waveform metrics: exact for piecewise-linear breakpoints, numerical for sampled solver output.

``piecewise``     exact mean, RMS and peak of piecewise-linear waveforms given by breakpoints, and the
                  triangular-ripple RMS formula (standard library only; used by the analytical models).
``metrics``       trapezoidal metrics on non-uniformly sampled waveforms (numpy), for solver output. For a
                  waveform that is linear between its samples the average and the peak agree with
                  ``piecewise`` exactly; the RMS converges to it with the square of the sample step
                  (``tests/test_metrics.py`` checks both on the SPS series current).
``dataset``       solver-independent waveform storage (HDF5 + JSON) with units and provenance.
``steady_state``  periodic steady-state window detection.
``plots``         matplotlib figures (the ``plot`` extra).

Nothing is imported here so that ``aipe_electrical.waveforms.piecewise`` stays usable without numpy.
"""
