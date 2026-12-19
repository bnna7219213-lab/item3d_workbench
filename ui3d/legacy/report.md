# 立体 UI 验证集报告（mode=legacy）

- 样本 50，成功 50；技术可用 0，形状合理 49，综合可用 0（数值）
- 平均 IoU 0.608，轮廓 F1 0.5032，真孔 IoU 0.0，贴图色差 64.8302，侧壁色差 140.5138
- 平均面数 46409.7，平均厚宽比 0.1624

| id | 类别 | IoU | 轮廓F1 | 真孔IoU | 贴图色差 | 侧壁色差 | 面数 | 厚宽比 | 技术 | 形状 | 未通过 | 备注 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D01_button_round_a | 按钮 | 0.594 | 0.358 | - | 55.67 | 178.35 | 93972 | 0.300 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D02_button_pill_start | 按钮 | 0.685 | 0.154 | - | 71.68 | 218.23 | 36740 | 0.133 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D03_button_pill_green | 按钮 | 0.960 | 0.922 | - | 41.2 | 187.75 | 48696 | 0.155 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D04_button_new_level | 按钮 | 0.141 | 0.029 | - | 43.31 | 86.58 | 25340 | 0.134 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D05_button_chat_dark | 按钮 | 0.269 | 0.322 | - | 33.09 | 197.51 | 43616 | 0.188 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D06_button_search | 按钮 | 0.126 | 0.044 | - | 79.71 | 59.48 | 9706 | 0.065 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D07_button_start_game | 按钮 | 0.971 | 0.478 | - | 74.0 | 110.0 | 15392 | 0.064 | ✗ | ✓ | watertight, winding, tri_budget, uv_no_degenerate, normalized, export_valid | - |
| D08_button_create_folder | 按钮 | 0.909 | 0.207 | - | 62.7 | 146.76 | 13228 | 0.203 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D09_button_wood_save | 按钮 | 0.175 | 0.141 | - | 35.22 | 88.93 | 18630 | 0.056 | ✗ | ✓ | tri_budget, normalized | - |
| D10_button_pause_push | 按钮 | 0.099 | 0.000 | - | 113.41 | 187.04 | 11620 | 0.157 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D11_button_playstation | 按钮 | 0.996 | 0.731 | - | 4.13 | 32.7 | 65776 | 0.242 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D12_button_clash_chat | 按钮 | 0.329 | 0.023 | - | 90.88 | 157.72 | 59096 | 0.169 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D13_button_sushi_play | 按钮 | 0.747 | 0.479 | - | 44.7 | 167.04 | 44040 | 0.141 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D14_switch_flip | 开关 | 0.085 | 0.511 | - | 76.34 | 31.65 | 11708 | 0.035 | ✗ | ✓ | tri_budget, normalized | - |
| D15_ring_orb | 控件 | 0.376 | 0.531 | - | 66.0 | 174.67 | 75194 | 0.164 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D16_joystick | 控件 | 0.980 | 0.991 | - | 37.24 | 90.95 | 66164 | 0.197 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D17_bar_clash_purple | 进度条 | 0.959 | 0.979 | - | 73.94 | 133.77 | 23308 | 0.090 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D18_bar_sushi_green | 进度条 | 0.209 | 0.000 | - | 78.11 | 197.18 | 6884 | 0.060 | ✗ | ✓ | tri_budget, normalized | - |
| D19_bar_sushi_2of3 | 进度条 | 0.186 | 0.000 | - | 107.61 | 152.91 | 8388 | 0.108 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D20_gauge_ring | 进度条 | 0.506 | 0.830 | 0.00 | 118.26 | 109.15 | 74220 | 0.251 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| D21_badge_diamond | 徽章 | 0.963 | 0.990 | - | 87.65 | 148.38 | 116604 | 0.251 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D22_badge_tower | 徽章 | 0.171 | 0.007 | - | 109.66 | 111.38 | 14444 | 0.026 | ✗ | ✓ | tri_budget, normalized | - |
| D23_badge_sword | 徽章 | 0.195 | 0.436 | - | 64.39 | 133.98 | 15272 | 0.045 | ✗ | ✓ | tri_budget, normalized | - |
| D24_badge_vip_tag | 徽章 | 0.928 | 0.873 | - | 57.61 | 146.19 | 34484 | 0.121 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D25_badge_tennis_medal | 徽章 | 0.236 | 0.307 | - | 131.22 | 150.86 | 15286 | 0.036 | ✗ | ✓ | tri_budget, normalized | - |
| D26_badge_tennis_rackets | 徽章 | 0.179 | 0.310 | - | 98.26 | 153.7 | 17078 | 0.035 | ✗ | ✓ | tri_budget, normalized | - |
| D27_panel_vip_frame | 面板 | 0.181 | 0.000 | - | 87.76 | 198.12 | 22058 | 0.053 | ✗ | ✓ | tri_budget, normalized | - |
| D28_panel_sushi_tall | 面板 | 0.114 | 0.097 | - | 93.44 | 136.2 | 8636 | 0.024 | ✗ | ✓ | tri_budget, normalized | - |
| D29_icon_coin | 图标 | 0.178 | 0.201 | - | 110.91 | 183.56 | 22980 | 0.049 | ✗ | ✓ | tri_budget, normalized | - |
| D30_icon_gold_pouch | 图标 | 0.245 | 0.110 | - | 92.2 | 175.11 | 27146 | 0.048 | ✗ | ✓ | tri_budget, normalized | - |
| D31_icon_cart_glass | 图标 | 0.819 | 0.000 | - | 43.13 | 39.83 | 69122 | 0.216 | ✗ | ✓ | watertight, winding, tri_budget, uv_no_degenerate, normalized, export_valid | - |
| D32_icon_helmet | 图标 | 0.334 | 0.079 | - | 64.69 | 49.72 | 37220 | 0.224 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| D33_icon_compass | 图标 | 0.495 | 0.097 | - | 76.54 | 35.53 | 54348 | 0.312 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I01_icon_play | 图标 | 0.991 | 0.973 | - | 19.26 | 73.51 | 78392 | 0.263 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I02_icon_setting | 图标 | 0.773 | 0.848 | 0.00 | 32.28 | 239.31 | 96468 | 0.286 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| I03_switch_toggle | 开关 | 0.989 | 0.865 | - | 40.59 | 186.23 | 57064 | 0.200 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I04_icon_trophy | 图标 | 0.926 | 0.834 | 0.00 | 44.44 | 91.43 | 71136 | 0.232 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| I05_icon_key | 图标 | 0.760 | 0.875 | 0.00 | 55.88 | 263.08 | 55528 | 0.208 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| I06_icon_star | 图标 | 0.984 | 1.000 | - | 17.84 | 185.28 | 76088 | 0.247 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I07_icon_lock | 图标 | 0.853 | 0.568 | 0.00 | 56.2 | 350.16 | 86288 | 0.296 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| I08_icon_zoom | 图标 | 0.984 | 0.982 | - | 33.36 | 95.46 | 67936 | 0.261 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I09_badge_medal | 徽章 | 0.986 | 0.974 | - | 44.81 | 124.96 | 78864 | 0.295 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| I10_icon_gift_iso | 图标 | 0.988 | 0.987 | - | 34.7 | 181.96 | 99460 | 0.347 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| O01_button_fantasy | 按钮 | 0.743 | 0.015 | - | 43.5 | 123.3 | 28608 | 0.109 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| O02_button_ornate | 按钮 | 0.987 | 0.959 | - | 19.48 | 0.1 | 40892 | 0.112 | ✗ | ✓ | watertight, winding, tri_budget, uv_no_degenerate, normalized, export_valid | - |
| O03_bar_loading | 进度条 | 0.957 | 0.991 | - | 30.99 | 17.08 | 16360 | 0.046 | ✗ | ✓ | watertight, winding, tri_budget, normalized, export_valid | - |
| O04_panel_window | 面板 | 0.982 | 0.996 | - | 21.29 | 131.51 | 87352 | 0.214 | ✗ | ✓ | watertight, winding, tri_budget, uv_no_degenerate, normalized, export_valid | - |
| A01_button_ai | 按钮 | 0.969 | 0.865 | - | 93.29 | 253.64 | 59336 | 0.218 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized | - |
| A02_bar_health_ai | 进度条 | 0.615 | 0.659 | 0.00 | 144.96 | 189.9 | 22724 | 0.084 | ✗ | ✓ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
| A03_compass_ai | 控件 | 0.573 | 0.529 | 0.00 | 83.98 | 147.85 | 91592 | 0.351 | ✗ | ✗ | tri_budget, uv_no_degenerate, normalized, holes_kept | - |
