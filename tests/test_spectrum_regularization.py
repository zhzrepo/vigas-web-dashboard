from services.spectrum_regularization import build_regular_options_from_raw


def _raw(**updates):
    data = {
        "fit_regular": True,
        "theta_deg": "30.0",
        "fit_regular_rb_center": 1.2,
        "fit_regular_rb_min": 0.8,
        "fit_regular_rb_max": 1.6,
        "fit_regular_lambda_center": 11.0,
        "fit_regular_lambda_band": 3.0,
        "fit_regular_tau_sigma_max": 9.0,
        "fit_regular_lambda_tau": 7.0,
        "fit_regular_rb_l_center": 1.1,
        "fit_regular_rb_l_min": 0.7,
        "fit_regular_rb_l_max": 1.5,
        "fit_regular_lambda_rb_l_center": 12.0,
        "fit_regular_lambda_rb_l_band": 4.0,
        "fit_regular_rb_r_center": 1.3,
        "fit_regular_rb_r_min": 0.9,
        "fit_regular_rb_r_max": 1.7,
        "fit_regular_lambda_rb_r_center": 13.0,
        "fit_regular_lambda_rb_r_band": 5.0,
        "fit_regular_lambda_mu": 2.0,
        "fit_regular_mu_width": 18.0,
    }
    data.update(updates)
    return data


def test_regular_options_gauss_does_not_enable_tau_constraint():
    opts = build_regular_options_from_raw(_raw(), mode=0, mu_peak=1234.0)

    assert opts["enabled"] is True
    assert opts["constraint_mode"] == "gauss"
    assert opts["mu_peak"] == 1234.0
    assert opts["rb_center"] == 1.2
    assert opts["lambda_tau"] == 0.0
    assert opts["tau_sigma_max"] == 0.0


def test_regular_options_split_keeps_left_right_rb_separate():
    opts = build_regular_options_from_raw(_raw(), mode=2, mu_peak=1234.0)

    assert opts["constraint_mode"] == "split"
    assert opts["rb_l_center"] == 1.1
    assert opts["rb_r_center"] == 1.3
    assert opts["lambda_rb_l_band"] == 4.0
    assert opts["lambda_rb_r_band"] == 5.0
    assert opts["lambda_tau"] == 0.0


def test_regular_options_emg_keeps_tau_constraint():
    opts = build_regular_options_from_raw(_raw(theta_deg="25 30"), mode=3, mu_peak=1234.0)

    assert opts["constraint_mode"] == "emg"
    assert opts["theta_deg"] == 25.0
    assert opts["lambda_tau"] == 7.0
    assert opts["tau_sigma_max"] == 9.0


def test_regular_options_disabled_when_toggle_is_off():
    opts = build_regular_options_from_raw(_raw(fit_regular=False), mode=3, mu_peak=1234.0)

    assert opts["enabled"] is False
    assert opts["constraint_mode"] == "emg"
