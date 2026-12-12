/** Ask ALIP's answer reader: Markdown becomes React elements, never HTML. Data is SYNTHETIC. */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { Markdown } from "./markdown";

function show(text: string) {
  return render(
    <MemoryRouter>
      <Markdown text={text} />
    </MemoryRouter>,
  );
}

describe("Markdown", () => {
  it("renders headings, lists, tables and a citation link to a page of this server", () => {
    const { container } = show(
      [
        "## Short answer",
        "The memo lists **three** articles [synthetic.pdf, p. 4](/cases/1/books/2/pages/4).",
        "",
        "1. first",
        "2. second",
        "",
        "| Memo | Article |",
        "| --- | --- |",
        "| 12 | file 14 |",
      ].join("\n"),
    );
    expect(screen.getByRole("heading", { name: "Short answer" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "synthetic.pdf, p. 4" })).toHaveAttribute("href", "/cases/1/books/2/pages/4");
    expect(container.querySelectorAll("ol li")).toHaveLength(2);
    expect(screen.getByRole("table")).toBeInTheDocument();
  });

  it("never turns text into HTML, and drops links to other sites", () => {
    const { container } = show('<img src=x onerror="alert(1)"> [elsewhere](https://evil.example/x)');
    expect(container.querySelector("img")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
    expect(container.textContent).toContain("<img src=x");
  });
});
