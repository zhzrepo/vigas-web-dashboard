from services.spectrum_scan import _score_fit_scan_row, _score_target_fit


def _row(**updates):
    row = {
        "target_ok": True,
        "accepted_ok": True,
        "main_peak_ok": True,
        "coverage_ok": True,
        "shape_ok": True,
        "core_nrmse": 0.02,
        "reduced_chi2_poisson": 1.1,
        "nrmse": 0.03,
        "tau_sigma": 2.0,
        "margin_rms": 4.0,
        "width": 200.0,
        "e_incident_rb_primary": 1.2,
    }
    row.update(updates)
    return row


def test_scan_score_prioritizes_main_peak_coverage_shape_before_residuals():
    good = _row(core_nrmse=0.05)
    bad_main_peak = _row(main_peak_ok=False, core_nrmse=0.001)

    assert _score_target_fit(good) < _score_target_fit(bad_main_peak)
    assert _score_fit_scan_row(good, target_rb=1.5) < _score_fit_scan_row(bad_main_peak, target_rb=1.5)


def test_scan_score_penalizes_target_miss_first():
    target_met = _row(target_ok=True, e_incident_rb_primary=1.49)
    target_miss = _row(target_ok=False, e_incident_rb_primary=1.0, core_nrmse=0.0)

    assert _score_fit_scan_row(target_met, target_rb=1.5) < _score_fit_scan_row(target_miss, target_rb=1.5)
