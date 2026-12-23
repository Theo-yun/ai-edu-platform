cmake_minimum_required(VERSION 3.16)
project(homework_cpp LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_compile_options(-Wall -Wextra -Werror)

add_library(calculator src/calculator.cpp)
target_include_directories(calculator PUBLIC src)

add_executable(test_calculator tests/test_calculator.cpp)
target_link_libraries(test_calculator PRIVATE calculator)
enable_testing()
add_test(NAME calculator COMMAND test_calculator)
