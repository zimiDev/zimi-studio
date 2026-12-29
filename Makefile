.PHONY: up serve docker-up docker-down test test-browser test-footage security-check styles inspect clean-cache

PY := $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)

up:
	./start.sh
serve: up
docker-up:
	mkdir -p input output projects library/brands library/templates library/trends
	docker compose --profile editor up --build -d editor
	@echo "VIDROK: http://127.0.0.1:8765"
docker-down:
	docker compose --profile editor down
test:
	$(PY) -m unittest discover -s tests -v
test-footage:
	$(PY) scripts/real_footage_test.py --allow-network
test-browser:
	$(PY) tests/browser_e2e.py
security-check:
	$(PY) scripts/security_check.py
styles:
	$(PY) -m studio.cli styles
inspect:
	$(PY) -m studio.cli inspect
# Removes only regenerable analysis/transcript cache.
clean-cache:
	rm -rf projects/.cache
