import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

// vitest `globals: false` => RTL's automatic cleanup is not registered; do it explicitly.
afterEach(() => cleanup());
