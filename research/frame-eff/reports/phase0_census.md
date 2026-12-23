# Frame Execution Efficiency (Phase 0) Summary

| Game/Run | Frames | CB/f | RP/f | CS/f | Blit/f | Non-RT RP% | Non-RT MB/f | Res ms/f | Res max us | StageAll>=5/f | Phase 1 Gate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| oot-kk | 300 | 8.10 | 118.0 | 3.9 | 25.1 | 99.2% | 470.2 | 0.100 | 1085 | 5 | TRIGGER |
| oot-ct | 300 | 7.45 | 128.5 | 3.8 | 25.8 | 98.8% | 585.9 | 0.108 | 2366 | 4 | TRIGGER |
| pragmata | 300 | 9.83 | 107.0 | 20.0 | 40.9 | 100.0% | 276.6 | 0.006 | 172 | 4 | TRIGGER |
| orbitals | 900 | 5.89 | 52.5 | 0.0 | 5.6 | 99.2% | 674.1 | 0.027 | 3237 | 3 | TRIGGER |
| dk | 450 | 8.98 | 96.8 | 0.0 | 10.1 | 97.8% | 321.5 | 0.001 | 77 | 4 | TRIGGER |

## oot-kk (300 frames)
- Flags: non_rt_rp_end (99.2%, 470.2 MB/f); stage_all>=5/f (5 sites, max m4_end:3699 36.2/f)

### `rp_end` Buckets
| Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---:|---:|---:|
| other | 95.07 | 0.97 | 366.46 |
| clear_only | 8.55 | 2.92 | 39.83 |
| cs_split | 4.87 | 0.00 | 40.09 |
| fb_feedback | 1.46 | 0.00 | 23.82 |
| rt_change | 0.85 | 0.00 | 8.19 |

### Top `rp_end` Sites
| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---|---:|---:|---:|
| `mtl_exec:35252` | other | 84.50 | 0.00 | 277.69 |
| `mtl_sub_commit:6033` | other | 9.48 | 0.97 | 88.23 |
| `dispatch_:32087` | cs_split | 4.87 | 0.00 | 40.09 |
| `clear_tex:34530` | clear_only | 3.92 | 0.00 | 26.77 |
| `lc_land_group:30345` | clear_only | 2.92 | 2.92 | 9.41 |
| `lc_land:30369` | clear_only | 1.22 | 0.00 | 3.56 |
| `mtl_exec:35378` | other | 0.97 | 0.00 | 0.54 |
| `fb_depth_rule:28685` | fb_feedback | 0.97 | 0.00 | 17.32 |
| `pass_split_try:34748` | rt_change | 0.61 | 0.00 | 8.14 |
| `lc_land_group:30339` | clear_only | 0.49 | 0.00 | 0.09 |

### Top `MTLStageAll` Sites
| Site | Kind | Hits/f |
|---|---|---:|
| `m4_end:3699` | before | 36.25 |
| `enc_r_begin_pass:3915` | after | 29.41 |
| `blit_open:4040` | after | 25.07 |
| `enc_r_begin:3925` | after | 7.26 |
| `enc_r_begin_pass:3914` | after | 5.19 |
| `enc_c_begin:4007` | after | 3.89 |
| `ad_flush_mid:31071` | after | 3.35 |
| `mfx_order:34130` | after | 0.97 |
| `mfx_order:34134` | before | 0.97 |
| `up_flush:7053` | after | 0.01 |

## oot-ct (300 frames)
- Flags: non_rt_rp_end (98.8%, 585.9 MB/f); stage_all>=5/f (4 sites, max m4_end:3699 34.0/f); residency (0.108 ms/f, max 2366 us)

### `rp_end` Buckets
| Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---:|---:|---:|
| other | 111.35 | 0.95 | 482.00 |
| clear_only | 4.95 | 1.91 | 34.96 |
| cs_split | 4.76 | 0.00 | 39.23 |
| fb_feedback | 1.91 | 0.00 | 29.69 |
| rt_change | 1.44 | 0.00 | 11.70 |

### Top `rp_end` Sites
| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---|---:|---:|---:|
| `mtl_exec:35252` | other | 99.40 | 0.00 | 395.13 |
| `mtl_sub_commit:6033` | other | 9.28 | 0.95 | 86.27 |
| `dispatch_:32087` | cs_split | 4.76 | 0.00 | 39.23 |
| `lc_land_group:30345` | clear_only | 1.91 | 1.91 | 9.22 |
| `mtl_exec:35378` | other | 1.89 | 0.00 | 0.56 |
| `lc_land:30369` | clear_only | 1.20 | 0.00 | 16.06 |
| `pass_split_try:34748` | rt_change | 1.19 | 0.00 | 11.64 |
| `clear_tex:34530` | clear_only | 1.15 | 0.00 | 9.54 |
| `fb_depth_rule:28685` | fb_feedback | 0.95 | 0.00 | 16.97 |
| `fb_ds_before_write:28110` | fb_feedback | 0.95 | 0.00 | 12.73 |

### Top `MTLStageAll` Sites
| Site | Kind | Hits/f |
|---|---|---:|
| `m4_end:3699` | before | 33.97 |
| `blit_open:4040` | after | 25.77 |
| `enc_r_begin_pass:3915` | after | 23.76 |
| `enc_r_begin_pass:3914` | after | 6.71 |
| `enc_r_begin:3925` | after | 4.11 |
| `enc_c_begin:4007` | after | 3.81 |
| `ad_flush_mid:31071` | after | 3.25 |
| `mfx_order:34134` | before | 0.95 |
| `mfx_order:34130` | after | 0.95 |
| `up_flush:7053` | after | 0.14 |

## pragmata (300 frames)
- Flags: non_rt_rp_end (100.0%, 276.6 MB/f); stage_all>=5/f (4 sites, max m4_end:3699 62.9/f)

### `rp_end` Buckets
| Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---:|---:|---:|
| other | 80.90 | 0.43 | 179.89 |
| cs_split | 16.53 | 0.00 | 78.80 |
| clear_only | 6.57 | 6.57 | 15.07 |
| blit_split | 1.00 | 0.00 | 2.86 |

### Top `rp_end` Sites
| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---|---:|---:|---:|
| `mtl_exec:35252` | other | 71.00 | 0.00 | 145.80 |
| `dispatch_:32087` | cs_split | 16.53 | 0.00 | 78.80 |
| `lc_land_group:30345` | clear_only | 6.57 | 6.57 | 15.07 |
| `mtl_exec:35378` | other | 5.85 | 0.00 | 18.61 |
| `mtl_sub_commit:6033` | other | 4.05 | 0.43 | 15.48 |
| `copy_t2t_enc:33620` | blit_split | 1.00 | 0.00 | 2.86 |

### Top `MTLStageAll` Sites
| Site | Kind | Hits/f |
|---|---|---:|
| `m4_end:3699` | before | 62.93 |
| `blit_open:4040` | after | 40.93 |
| `enc_r_begin_pass:3915` | after | 33.00 |
| `enc_c_begin:4007` | after | 20.00 |
| `ad_flush_mid:31071` | after | 4.00 |
| `enc_r_begin:3925` | after | 2.00 |
| `enc_r_begin_pass:3914` | after | 2.00 |
| `mfx_order:34130` | after | 1.00 |
| `mfx_order:34134` | before | 1.00 |

## orbitals (900 frames)
- Flags: non_rt_rp_end (99.2%, 674.1 MB/f); stage_all>=5/f (3 sites, max enc_r_begin_pass:3915 11.9/f); residency (0.027 ms/f, max 3237 us)

### `rp_end` Buckets
| Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---:|---:|---:|
| other | 49.70 | 0.00 | 668.31 |
| clear_only | 2.32 | 2.32 | 5.76 |
| rt_change | 0.44 | 0.00 | 46.89 |

### Top `rp_end` Sites
| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---|---:|---:|---:|
| `mtl_exec:35252` | other | 41.34 | 0.00 | 568.70 |
| `mtl_exec:35162` | other | 7.43 | 0.00 | 63.89 |
| `lc_land_group:30345` | clear_only | 2.32 | 2.32 | 5.76 |
| `draw_body:31431` | other | 0.93 | 0.00 | 35.72 |
| `pass_split_try:34748` | rt_change | 0.44 | 0.00 | 46.89 |

### Top `MTLStageAll` Sites
| Site | Kind | Hits/f |
|---|---|---:|
| `enc_r_begin_pass:3915` | after | 11.86 |
| `m4_end:3699` | before | 5.62 |
| `blit_open:4040` | after | 5.61 |
| `up_begin:7139` | after | 0.00 |
| `up_flush:7053` | after | 0.00 |

## dk (450 frames)
- Flags: non_rt_rp_end (97.8%, 321.5 MB/f); stage_all>=5/f (4 sites, max enc_r_begin_pass:3854 16.9/f)

### `rp_end` Buckets
| Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---:|---:|---:|
| other | 76.25 | 1.00 | 256.01 |
| clear_only | 5.97 | 5.85 | 1.04 |
| cs_split | 4.32 | 0.00 | 28.63 |
| fb_feedback | 3.35 | 0.00 | 33.14 |
| rt_change | 2.06 | 0.00 | 9.09 |
| blit_split | 1.81 | 0.00 | 2.71 |

### Top `rp_end` Sites
| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |
|---|---|---:|---:|---:|
| `mtl_exec:34776` | other | 63.37 | 1.00 | 199.48 |
| `draw_body:31262` | other | 8.00 | 0.00 | 0.17 |
| `lc_land_group:29869` | clear_only | 5.85 | 5.85 | 0.05 |
| `dispatch_:31611` | cs_split | 4.32 | 0.00 | 28.63 |
| `pass_split_try:34272` | rt_change | 2.06 | 0.00 | 9.09 |
| `draw_body:30901` | other | 2.00 | 0.00 | 11.87 |
| `mtl_sub_commit:5971` | other | 1.88 | 0.00 | 42.52 |
| `copy_t2t_enc:33144` | blit_split | 1.81 | 0.00 | 2.71 |
| `fb_ds_before_write:27634` | fb_feedback | 1.66 | 0.00 | 14.77 |
| `fb_depth_rule:28209` | fb_feedback | 1.00 | 0.00 | 10.88 |

### Top `MTLStageAll` Sites
| Site | Kind | Hits/f |
|---|---|---:|
| `enc_r_begin_pass:3854` | after | 16.94 |
| `m4_end:3638` | before | 13.13 |
| `enc_r_begin_pass:3853` | after | 11.88 |
| `blit_open:3979` | after | 10.13 |
| `ad_flush_mid:30595` | after | 3.88 |
| `enc_r_begin:3864` | after | 3.00 |
| `mfx_order:33654` | after | 1.00 |
| `mfx_order:33658` | before | 1.00 |
