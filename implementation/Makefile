PYTHON ?= python3
JOBS ?= 2
COMPILE_JOBS ?= 2
.PHONY: reproduce rtl model isolated ppa report images package

# The instruction images are included. "make images" also rebuilds them.
reproduce: rtl model isolated ppa
	$(MAKE) report

rtl:
	$(PYTHON) scripts/verify_rtl.py

model:
	$(PYTHON) simulator/correlate.py

isolated:
	$(PYTHON) isolated/run.py

ppa:
	$(PYTHON) scripts/measure.py --jobs $(JOBS) --compile-jobs $(COMPILE_JOBS)

images:
	$(PYTHON) scripts/build_images.py software/images

report:
	$(PYTHON) report/render.py

package: report
	$(PYTHON) report/package.py
