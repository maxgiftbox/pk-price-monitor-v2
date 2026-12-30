import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ReviewCard } from "../routes/ConsumerVoiceDashboard";
import { Market } from "../routes/WeeklyBriefDashboard";

describe("detail side panel", () => {
  it("shows the whole market post and gives focus back on Esc", () => {
    const item = { category: "Regulation", account: "PhoneWorld", date: "2026-12-14", summary: "PTA finished its survey in Prem Nagar and U…", url: "https://example.com/p", heading: "PTA finished its survey in Prem Nagar and Umerkot.", intro: "", body: "Coverage gaps were found." };
    render(<Market data={{ market: [item], country_name: "Pakistan", totals: { posts: 1 } as never }} />);
    const card = screen.getByRole("button", { name: /PTA finished/ });
    card.focus();
    fireEvent.click(card);
    expect(screen.getByRole("dialog", { name: item.heading })).toBeTruthy();
    expect(screen.getByText("Coverage gaps were found.")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open original post/ }).getAttribute("href")).toBe(item.url);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(card);
  });

  it("shows every tag and photo of a review and stays closed after the close button", () => {
    const review = { id: "1", productId: "1", productName: "Galaxy A17", brand: "Samsung", venture: "PK", date: "2026-12-20", rating: 5, sentiment: "positive" as const, review: "Great phone", upvotes: 2, tags: ["Battery", "Camera", "Delivery"], images: ["https://example.com/1.jpg", "https://example.com/2.jpg"] };
    render(<ReviewCard review={review} />);
    expect(screen.queryByText("Delivery")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Galaxy A17" }));
    expect(screen.getByText("Delivery")).toBeTruthy();
    expect(screen.getAllByAltText(/Customer photo/)).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByAltText("Galaxy A17 customer photo 1"));
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("shows the comment ID and copies it without opening the review", async () => {
    cleanup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    const review = { id: "1", commentId: "PK-00012", productId: "1", productName: "Galaxy A17", brand: "Samsung", venture: "PK", date: "2026-12-20", rating: 1, sentiment: "negative" as const, review: "Heating", upvotes: 0, tags: [], images: [] };
    render(<ReviewCard review={review} />);
    fireEvent.click(screen.getByRole("button", { name: "Copy comment ID PK-00012" }));
    expect(writeText).toHaveBeenCalledWith("PK-00012");
    expect(await screen.findByText("Copied")).toBeTruthy();
    expect(screen.queryByRole("dialog")).toBeNull();
    vi.unstubAllGlobals();
  });
});
