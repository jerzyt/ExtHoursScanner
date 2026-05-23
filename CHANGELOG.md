# Changelog -- Extended Hours Liquidity Scanner

All notable changes documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [1.0.0] -- 2026-05-20

### Added
- Initial release.
- Live terminal dashboard via Rich library, 1-second visual refresh.
- S&P 500 component list fetched from Wikipedia at startup.
- Batched IBKR market data subscriptions (50 symbols/batch) to respect rate limits.
- Micro futures section pinned at top: MES, MNQ, MCL.
- Liquidity score: dollar volume / (spread% + 0.05).
- Spread color coding: green <0.1%, yellow 0.1-0.5%, red >0.5%.
- Session auto-detection: pre-market, regular, post-market, closed.
- Demo mode (--demo flag) with synthetic data for testing without IBKR connection.
- Configurable via config.py: port, batch size, top-N, filters, score floor.
- Earth-tone color palette (#B84100, #CF8A23, #CFA76B) consistent with PineScripts project.
