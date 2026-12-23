CXX ?= g++
CXXFLAGS ?= -std=c++17 -Wall -Wextra -Werror -O2

.PHONY: all build test coverage clean

all: build/test_calculator

build:
	mkdir -p build

build/test_calculator: build src/calculator.cpp tests/test_calculator.cpp src/calculator.hpp
	$(CXX) $(CXXFLAGS) -Isrc src/calculator.cpp tests/test_calculator.cpp -o build/test_calculator

test: build/test_calculator
	./build/test_calculator

coverage:
	$(MAKE) clean
	$(MAKE) CXXFLAGS="$(CXXFLAGS) --coverage" build/test_calculator
	./build/test_calculator
	gcovr --root . --exclude tests --txt-summary --xml coverage.xml --fail-under-line 70

clean:
	rm -rf build coverage.xml
