#
# Usable Makefile notes:
#     .PHONY means always run this target even if the files are up to date
#   Variable assignment:
#     :=  immediate assignment (evaluated when read)
#      =  lazy assignment (evaluated when used)

# use bash instead of old sh
SHELL := bash

# Detect OS cleanly without overwriting the environment's OS variable.
ifeq ($(OS),Windows_NT) # on Windows, the OS variable is set to Windows_NT
	DETECTED_OS := windows
else                    # otherwise OS is not set
	DETECTED_OS := $(shell uname -s | tr '[:upper:]' '[:lower:]')
endif

# The target platform (linux, linux32, osx, or windows). It is derived from the
# detected OS when not supplied explicitly and is exported for the bin/ scripts
# and for CI. PLATFORM only says what we are building for - it does not select
# the INX layout, that is what BUILD_DIST is for.
#
# BUILD used to carry these two meanings at once. It is retired now: if someone
# still passes it (for example `BUILD=linux32 make distlocal` or, equivalently,
# in the environment), we warn and use it as the platform so that old scripts
# keep working instead of silently building for the wrong target.
ifneq ($(BUILD),)
ifeq ($(MAKELEVEL),0)
$(warning BUILD is deprecated, use PLATFORM instead (got BUILD=$(BUILD)))
endif
endif

ifndef PLATFORM
	ifeq ($(BUILD),)
		ifeq ($(DETECTED_OS),darwin)
			PLATFORM := osx
		else ifeq ($(DETECTED_OS),linux)
			PLATFORM := linux
		else
			PLATFORM := windows
		endif
	else
		PLATFORM := $(BUILD)
	endif
endif
# Keep PLATFORM available to shell build scripts and standalone targets such as
# PLATFORM=linux32 make version. INX mode is controlled separately by BUILD_DIST.
export PLATFORM

# Detect Python using standard virtual environment conventions.
ifeq ($(OS),Windows_NT)
	VENV_BIN := Scripts
	PYTHON_EXE := python.exe
else
	VENV_BIN := bin
	PYTHON_EXE := python
endif

ifneq ($(VIRTUAL_ENV),)
	ACTIVE_PYTHON := $(VIRTUAL_ENV)/$(VENV_BIN)/$(PYTHON_EXE)
endif

# Common local virtual environment directory names used by venv, virtualenv,
# Poetry, PDM, pipenv, hatch, uv, conda, and hand-rolled setups.
export LOCAL_VENV_PYTHON := $(firstword $(wildcard \
    .venv/$(VENV_BIN)/$(PYTHON_EXE) \
    venv/$(VENV_BIN)/$(PYTHON_EXE) \
    env/$(VENV_BIN)/$(PYTHON_EXE) \
    .env/$(VENV_BIN)/$(PYTHON_EXE) \
    virtualenv/$(VENV_BIN)/$(PYTHON_EXE) \
    .virtualenv/$(VENV_BIN)/$(PYTHON_EXE) \
))
SYSTEM_PYTHON := $(shell command -v python3 2>/dev/null || command -v python 2>/dev/null || command -v py 2>/dev/null)

# Allow an explicitly supplied interpreter to take precedence over auto-detection.
ifndef PYTHON_EXECUTABLE
ifneq ($(wildcard $(ACTIVE_PYTHON)),)
	PYTHON_EXECUTABLE := $(ACTIVE_PYTHON)
else ifneq ($(LOCAL_VENV_PYTHON),)
	PYTHON_EXECUTABLE := $(LOCAL_VENV_PYTHON)
else
	PYTHON_EXECUTABLE := $(SYSTEM_PYTHON)
endif
endif

# pybabel may live in the same venv as PYTHON_EXECUTABLE or be a system tool.
PYBABEL_EXECUTABLE := $(firstword $(wildcard $(dir $(PYTHON_EXECUTABLE))pybabel) $(shell command -v pybabel 2>/dev/null) $(shell command -v pybabel3 2>/dev/null))

# default target - debugging info
.PHONY: default
default:
	@echo "***************************"
	@echo "SHELL: ${SHELL}"
	@echo "Operating System: ${DETECTED_OS}"
	@echo "PLATFORM: ${PLATFORM}"
	@echo "SYSTEM_PYTHON: ${SYSTEM_PYTHON}"
	@echo "PYTHON_EXECUTABLE: ${PYTHON_EXECUTABLE}"

# PLATFORM identifies the target platform (linux, osx, or windows) and is also
# used by build scripts. It must not select the INX layout: make inx is a
# development operation, even when PLATFORM is set automatically.
# BUILD_DIST is a separate flag for distribution builds. It makes INX generation
# use packaged paths (../bin/...) and excludes development-only extensions.
# This separation was introduced because testing BUILD alone made every regular
# make inx look like a distribution build.
dist:
	BUILD_DIST=true $(MAKE) version locales inx
	PYTHON="$(PYTHON_EXECUTABLE)" bash bin/build-python
	bash bin/build-distribution-archives

distclean:
	rm -rf build dist inx locales artifacts win mac *.spec *.tar.gz *.zip *.deb *.rpm VERSION
	find . -type d -name "__pycache__" -exec rm -r {} +

distlocal:
# 	export VERSION=local-build; make distclean && make dist;
	$(MAKE) distclean
	$(MAKE) dist VERSION=local-build

manual:
	@echo "This target is deprecated. Use 'make inx' instead."
	$(MAKE) inx

.PHONY: inx
inx: version locales
ifndef BUILD_DIST
ifneq ($(LOCAL_VENV_PYTHON),)
# venv detected outside of a dist build, emit a shim to allow INX files to enter it.
	echo -e "#!/usr/bin/env bash\n" `pwd`/$(LOCAL_VENV_PYTHON) `pwd`/inkstitch.py '$$@' > inkstitch_venv.sh
	chmod +x inkstitch_venv.sh
endif
endif
	$(PYTHON_EXECUTABLE) bin/generate-inx-files;

# see action: .github/workflows/translations.yml and https://translate.inkstitch.org
.PHONY: messages.po
messages.po: inx
	rm -f messages.po
	xgettext inx/*.inx --its=its/inx.its -o messages-inx.po

	# There seems to be no proper way to set the charset to utf-8
	sed -i 's/charset=CHARSET/charset=UTF-8/g' messages-inx.po
	$(PYTHON_EXECUTABLE) bin/pystitch-gettext > pystitch-format-descriptions.py
	$(PYTHON_EXECUTABLE) bin/inkstitch-fonts-gettext > inkstitch-fonts-metadata.py
	$(PYTHON_EXECUTABLE) bin/inkstitch-tiles-gettext > inkstitch-tiles-metadata.py

	# NOTE: The old `rm -rf src/` step was removed. It used to delete a
	# temporary build-time directory to stop babel from scanning it, but `src/`
	# is never created by `make inx` or the current build scripts. Keeping it
	# would be dangerous for the planned refactor, where `src/` will hold the
	# main Python source tree.
	$(PYBABEL_EXECUTABLE) extract -o messages-babel.po -F babel.conf --add-location=full --add-comments=l10n,L10n,L10N --sort-by-file --strip-comments -k N_ -k '$$gettext' .
	rm pystitch-format-descriptions.py inkstitch-fonts-metadata.py inkstitch-tiles-metadata.py

	# msgcat merges the Python/Jinja2 strings (messages-babel.po) and the
	# INX strings (messages-inx.po) into a single messages.po catalog.
	msgcat -o messages.po messages-babel.po messages-inx.po
	rm -f messages-babel.po messages-inx.po

%.po: %.mo
	msgunfmt -o $@ $<

.PHONY: clean
clean:
	rm -f messages.po pystitch-format-descriptions.py

.PHONY: locales
locales:
	bash bin/generate-translation-files

.PHONY: version
version:
	bash bin/generate-version-file

# -----------------------------------------------------------
### Common development targets

# flake8 - check python code style
.PHONY: style
style:
	PYTHON="$(PYTHON_EXECUTABLE)" bash -x bin/style-check

.PHONY: type-check mypy
type-check mypy:
	$(PYTHON_EXECUTABLE) -m mypy

.PHONY: test
test:
	$(PYTHON_EXECUTABLE) -m pytest

# run all checks: tests, style and type-check
# order matters: cheapest first so failures show up quickly
.PHONY: check
check: style type-check test

# show all files in the repo that are ignored by git
# - skip .venv folder
.PHONY: ignored
ignored:
	@git ls-files --others --ignored --exclude-standard | grep -v .venv




