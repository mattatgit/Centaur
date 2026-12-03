#pragma once

// Include this after the fixture's shebang and before processing a real request.
inline constexpr char ompVersionCheck[] =
    "\nif [ \"$1\" = --version ]; then echo omp/19.3.0; exit 0; fi";
