from pathlib import Path

import numpy as np

from services.spectrum_service import SpectrumService


def _write_n42(path: Path, counts: list[int], rt: str = "PT10S", start: str = "2026-05-25T00:00:00") -> None:
    path.write_text(
        f'''<?xml version="1.0" encoding="UTF-8"?>
<N42InstrumentData>
  <RadMeasurement>
    <StartDateTime>{start}</StartDateTime>
    <RealTimeDuration>{rt}</RealTimeDuration>
    <Spectrum><ChannelData>{" ".join(map(str, counts))}</ChannelData></Spectrum>
  </RadMeasurement>
</N42InstrumentData>
''',
        encoding="utf-8",
    )


def test_n42_static_histogram_uses_channel_cover_counts(tmp_path):
    _write_n42(tmp_path / "CH1@0001.n42", [10, 0, 5, 0])
    svc = SpectrumService()

    res = svc.load_and_hist(
        {
            "sig_path": str(tmp_path),
            "ch_source": 1,
            "file_type": 1,
            "cal_c0": 0,
            "cal_c1": 1,
            "cut_e_min": 0,
            "cut_e_max": 4,
            "bin_width": 1,
            "reset_time_window": True,
            "force_reload": True,
        }
    )

    assert res["ok"] is True
    assert res["n_events"] == 15
    assert np.isclose(res["n_selected"], 15.0)
    assert np.allclose(res["spectrum"][:4], [10.0, 0.0, 5.0, 0.0])


def test_n42_time_window_scales_counts_by_interval_cover(tmp_path):
    _write_n42(tmp_path / "CH1@0001.n42", [10, 0, 5, 0], rt="PT10S")
    svc = SpectrumService()

    res = svc.load_and_hist(
        {
            "sig_path": str(tmp_path),
            "ch_source": 1,
            "file_type": 1,
            "cal_c0": 0,
            "cal_c1": 1,
            "cut_e_min": 0,
            "cut_e_max": 4,
            "bin_width": 1,
            "time_min_str": "2026/05/25 00:00:00",
            "time_max_str": "2026/05/25 00:00:05",
            "force_reload": True,
        }
    )

    assert res["ok"] is True
    assert np.isclose(res["n_selected"], 7.5)
    assert np.allclose(res["spectrum"][:4], [5.0, 0.0, 2.5, 0.0])


def test_n42_boundary_bin_keeps_partial_channel_overlap(tmp_path):
    _write_n42(tmp_path / "CH1@0001.n42", [10, 0, 0, 0])
    svc = SpectrumService()

    res = svc.load_and_hist(
        {
            "sig_path": str(tmp_path),
            "ch_source": 1,
            "file_type": 1,
            "cal_c0": 0,
            "cal_c1": 1,
            "cut_e_min": 0.25,
            "cut_e_max": 0.75,
            "bin_width": 0.5,
            "reset_time_window": True,
            "force_reload": True,
        }
    )

    assert res["ok"] is True
    assert np.isclose(res["n_selected"], 5.0)
    assert np.allclose(res["spectrum"], [5.0])
