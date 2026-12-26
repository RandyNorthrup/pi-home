import logging
import sys

from .service import Service, listener

logging.basicConfig(level=logging.INFO, format="%(message)s")
service = Service(listener(*sys.argv[1:2]))
try:
    service.run()
finally:
    service.close()
