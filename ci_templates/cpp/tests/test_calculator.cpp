#include <cmath>
#include <cstdlib>
#include <iostream>
#include <stdexcept>

#include "calculator.hpp"

#define CHECK(cond)                                                                                          \
  do {                                                                                                       \
    if (!(cond)) {                                                                                           \
      std::cerr << "FAIL: " << __FILE__ << ":" << __LINE__ << " " << #cond << std::endl;                     \
      std::exit(1);                                                                                          \
    }                                                                                                        \
  } while (0)

int main() {
  CHECK(homework::add(1, 2) == 3);
  CHECK(homework::divide(9, 3) == 3);
  bool threw = false;
  try {
    homework::divide(1, 0);
  } catch (const std::invalid_argument &) {
    threw = true;
  }
  CHECK(threw);
  std::cout << "all tests passed" << std::endl;
  return 0;
}
