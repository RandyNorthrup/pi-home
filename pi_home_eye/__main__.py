import logging
import sys

from .service import LARGE, SMALL, Service, listener

logging.basicConfig(level=logging.INFO, format="%(message)s")
small = "--small" in sys.argv
service = Service(listener(*[word for word in sys.argv[1:] if word != "--small"]), kind=SMALL if small else LARGE)
try:
    service.run()
finally:
    service.close()
