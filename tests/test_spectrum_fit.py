import numpy as np

from services.spectrum_fit import _fit_peak


def test_gaussian_fit_recovers_mean_and_sigma():
    e = np.linspace(900.0, 1100.0, 401)
    true_mu = 1000.0
    true_sigma = 18.0
    counts = 120.0 * np.exp(-0.5 * ((e - true_mu) / true_sigma) ** 2)

    result = _fit_peak(e, counts, 930.0, 1070.0, mode=0, linear=False, wls=False)

    assert result["fit_n_points"] > 0
    assert np.isclose(result["mean"][0], true_mu, atol=0.5)
    assert np.isclose(result["rms"][0], true_sigma, atol=0.5)
    assert np.isfinite(result["y_fit"]).sum() == result["fit_n_points"]

from services.spectrum_fit import _incident_energy_rb


def test_incident_energy_rb_uses_ch3_empirical_delta_e_formula():
    mean = np.array([1000.0])
    rms = np.array([10.0])  # fitted RB x = 1.0%

    _e_inc, delta_e = _incident_energy_rb(mean, rms, [30.0], ch_source=3)

    expected = 0.06275 * 1.0 ** 2 + 1.435 * 1.0 + 0.06217
    assert np.isclose(delta_e[0], expected)


def test_incident_energy_rb_keeps_default_formula_for_non_ch3():
    mean = np.array([1000.0])
    rms = np.array([10.0])

    _e_inc, delta_e = _incident_energy_rb(mean, rms, [30.0], ch_source=2)
    _e_inc_ch3, delta_e_ch3 = _incident_energy_rb(mean, rms, [30.0], ch_source=3)

    assert not np.isclose(delta_e[0], delta_e_ch3[0], equal_nan=False)


def test_flux_default_fit_range_uses_loaded_histogram_bins_not_spectrum_roi():
    from services.flux_service import FluxService

    e = np.linspace(0.0, 2000.0, 2001)
    counts = 100.0 * np.exp(-0.5 * ((e - 1500.0) / 25.0) ** 2)

    fit_min, fit_max, info = FluxService()._resolve_default_fit_range(
        e,
        counts,
        e_min_available=float(np.nanmin(e)),
        e_max_available=float(np.nanmax(e)),
    )

    assert np.isclose(fit_min, 0.0)
    assert np.isclose(fit_max, 2000.0)
    assert info["kind"] == "auto_bin"


def test_spectrum_default_fit_range_keeps_shape_based_roi():
    from services.spectrum_service import SpectrumService

    e = np.linspace(0.0, 2000.0, 2001)
    counts = 100.0 * np.exp(-0.5 * ((e - 1500.0) / 25.0) ** 2)

    fit_min, fit_max, info = SpectrumService()._resolve_default_fit_range(
        e,
        counts,
        e_min_available=float(np.nanmin(e)),
        e_max_available=float(np.nanmax(e)),
    )

    assert fit_min > 0.0
    assert fit_max < 2000.0
    assert info["peak_mode"] == "auto"
