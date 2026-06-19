#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""每日自动采集调度器 — 被 cron 调用，执行一次完整采集"""

import logging
import sys
from pathlib import Path

# 确保项目根在 path 中
sys.path.insert(0, str(Path(__file__).parent))

from auto_engine import AutoScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(
            Path(__file__).parent / "logs" / "auto_scraper.log",
            encoding="utf-8",
        ),
    ],
)

def main():
    config = Path(__file__).parent / "config.yaml"
    if not config.exists():
        logging.error(f"配置文件不存在: {config}")
        sys.exit(1)

    scraper = AutoScraper(str(config))
    result = scraper.run_all()

    # 返回码
    if result["errors"] > 5:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
