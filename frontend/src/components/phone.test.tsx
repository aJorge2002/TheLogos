import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  phone: vi.fn(),
  pairPhone: vi.fn(),
}));

vi.mock("../api/client", async (original) => {
  const actual = await original<typeof import("../api/client")>();
  return { ...actual, api: { ...actual.api, ...mocks } };
});

import { PhonePanel } from "./PhonePanel";

const link = { url: "http://192.168.1.23:8000/phone-login?pair=abc", qr: "data:image/svg+xml,x", expires_in: 300 };

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("PhonePanel", () => {
  it("shows a QR code only when asked for, on this computer", async () => {
    mocks.phone.mockResolvedValue({ enabled: true, this_computer: true });
    mocks.pairPhone.mockResolvedValue(link);
    render(<PhonePanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Show QR code" }));
    const image = await screen.findByAltText("QR code to connect your phone");
    expect(image.getAttribute("src")).toBe(link.qr);
    expect(screen.getByText(/Works once, for 5 minutes/)).toBeTruthy();
    expect(screen.getByText(link.url)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New code" }));
    expect(mocks.pairPhone).toHaveBeenCalledTimes(2);
  });

  it("explains how to turn phone access on", async () => {
    mocks.phone.mockResolvedValue({ enabled: false, this_computer: true });
    render(<PhonePanel />);
    expect(await screen.findByText(/Phone access is off/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers no code on a phone that is already connected", async () => {
    mocks.phone.mockResolvedValue({ enabled: true, this_computer: false });
    render(<PhonePanel />);
    expect(await screen.findByText(/This device is connected/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
