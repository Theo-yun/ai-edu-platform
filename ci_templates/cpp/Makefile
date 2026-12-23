CXX ?= g++
CXXFLAGS ?= -std=c++17 -Wall -Wextra -Werror -O2

.PHONY: all build test clean

all: build/test_calculator

build:
	mkdir -p build

build/test_calculator: build src/calculator.cpp tests/test_calculator.cpp src/calculator.hpp
	$(CXX) $(CXXFLAGS) -Isrc src/calculator.cpp tests/test_calculator.cpp -o build/test_calculator

test: build/test_calculator
	./build/test_calculator

clean:
	rm -rf build
