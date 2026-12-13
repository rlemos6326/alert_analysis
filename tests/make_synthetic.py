"""Write synthetic workbooks: `uv run python tests/make_synthetic.py --out tests/data/synthetic`."""

import logging

from alert_analysis.synthetic import main

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
