import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../src/App";

describe("App", () => {
  it("renders the product name", () => {
    render(<App />);
    expect(screen.getByText("教学工作台")).toBeInTheDocument();
  });
});
