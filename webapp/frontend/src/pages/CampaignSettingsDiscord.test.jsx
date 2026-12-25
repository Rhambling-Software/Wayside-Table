/**
 * Settings → Discord (CAMP-12), with the server stubbed.
 *
 * Lane 2 drew this working, so what is tested here is mostly the four ways it
 * goes wrong: a channel ID that is not one, a test the bot cannot pass, a
 * webhook Discord no longer knows, and the server left blank on purpose. Then
 * D67's silence (`IS-395`), the wire — including the one thing a reading of
 * the page cannot check, that an untouched webhook box does not blank a stored
 * credential — and `EX-038`'s re-read of the delivery status.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import CampaignSettingsDiscord, { channelIdError, guildIdError } from "./CampaignSettingsDiscord.jsx";

const api = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  updateCampaign: vi.fn(),
  testCampaignDiscord: vi.fn(),
  fetchDiscordGuilds: vi.fn(),
  fetchDiscordChannels: vi.fn(),
}));

vi.mock("../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

const CAMPAIGN = "c1";
const CHANNEL = "812774039285461001";
const GUILD = "418923700155285504";

const campaign = (over = {}) => ({
  id: CAMPAIGN,
  name: "The Amberwake Accord",
  owner: { id: "u-dana", display_name: "Dana Whitlock" },
  is_owner: true,
  guild_id: GUILD,
  notification_channel_id: CHANNEL,
  discord_webhook_url: "https://discord.com/api/webhooks/1/abcdef",
  discord_delivery_status: null,
  vote_notification_mode: "all_voted",
  ...over,
});

const broke = () => Object.assign(new Error("Server error"), { status: 500 });

function renderPage() {
  render(
    <MemoryRouter initialEntries={[`/campaigns/${CAMPAIGN}/settings/discord`]}>
      <Routes>
        <Route path="/campaigns/:id/settings/discord" element={<CampaignSettingsDiscord />} />
        <Route path="/campaigns/:id" element={<p>This week</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "gm" }]);
  api.fetchCampaign.mockResolvedValue(campaign());
  api.updateCampaign.mockImplementation(async (_id, body) => campaign(body));
  api.testCampaignDiscord.mockResolvedValue({ ok: true });
  // Unlinked by default (D226): every existing test below describes the
  // typed-ID fallback, which is also what an unlinked GM always sees.
  api.fetchDiscordGuilds.mockResolvedValue({ linked: false, guilds: [] });
  api.fetchDiscordChannels.mockResolvedValue({
    linked: false,
    text_channels: [],
    voice_channels: [],
  });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Discord · whose section it is", () => {
  it("is not offered to a player at all — not greyed, absent", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: CAMPAIGN, my_role: "player" }]);
    api.fetchCampaign.mockResolvedValue(campaign({ is_owner: false }));
    renderPage();

    expect(await screen.findByText("Not for you")).toBeInTheDocument();
    expect(screen.queryByLabelText("Channel")).toBeNull();
    expect(screen.queryByRole("button", { name: "Send a test message" })).toBeNull();
  });
});

describe("Discord · what is on the form", () => {
  it("is the server, the channel, the webhook and when votes are posted", async () => {
    renderPage();

    expect(await screen.findByLabelText("Server")).toHaveValue(GUILD);
    expect(screen.getByLabelText("Channel")).toHaveValue(CHANNEL);
    expect(screen.getByRole("radio", { name: "Once everyone has" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  it("never draws the stored webhook, and says one is set (CA-054)", async () => {
    renderPage();

    const hook = await screen.findByLabelText(/^Webhook/);
    expect(hook).toHaveValue("");
    expect(hook).toHaveAttribute("type", "password");
    expect(hook).toHaveAttribute("placeholder", "A webhook is set: leave blank to keep it");
    // The URL itself is a credential and is nowhere on the page.
    expect(document.body.textContent).not.toContain("abcdef");
  });

  it("says leaving the server blank posts by webhook only (CA-056)", async () => {
    renderPage();
    expect(
      await screen.findByText(/Leave it blank to post by webhook only\./),
    ).toBeInTheDocument();
  });

  it("says what a blank server costs — nothing recorded (CA-056)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ guild_id: null }));
    renderPage();

    expect(
      await screen.findByText(
        /posts go by webhook only, and the recording bot has no server to join, so nothing is recorded/,
      ),
    ).toBeInTheDocument();
  });
});

describe("Discord · nothing anywhere (IS-395, D67)", () => {
  it("says the campaign has gone quiet, and that nothing covers for it", async () => {
    api.fetchCampaign.mockResolvedValue(
      campaign({ guild_id: null, discord_webhook_url: null }),
    );
    renderPage();

    const banner = (await screen.findByText("Nothing is posted anywhere")).closest(".banner");
    expect(banner).toHaveTextContent(/There’s no server-wide fallback/);
    expect(banner).toHaveTextContent(/never post for a campaign/);
  });

  it("is not shown while either one of them can still deliver", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ guild_id: null }));
    renderPage();

    await screen.findByLabelText("Channel");
    expect(screen.queryByText("Nothing is posted anywhere")).toBeNull();
  });

  it("appears the moment a GM removes the last of the two, before saving", async () => {
    const user = userEvent.setup();
    api.fetchCampaign.mockResolvedValue(campaign({ guild_id: null }));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove the webhook" }));
    expect(screen.getByText("Nothing is posted anywhere")).toBeInTheDocument();
  });
});

describe("Discord · a channel ID that is not one (CA-057)", () => {
  it("says which of the three ways it is wrong", () => {
    expect(channelIdError("81277403928546100l")).toBe(
      "A channel ID is 17 to 20 digits and nothing else. This one ends in a letter.",
    );
    expect(channelIdError("8127 7403 9285 4610")).toBe(
      "A channel ID is 17 to 20 digits and nothing else. This one has something else in it.",
    );
    expect(channelIdError("8127740")).toBe(
      "A channel ID is 17 to 20 digits and nothing else. This one is 7 digits long.",
    );
    expect(channelIdError(CHANNEL)).toBeNull();
    // No channel at all is a state, not a mistake.
    expect(channelIdError("")).toBeNull();
  });

  it("marks the field itself wrong, not only the line under it", async () => {
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Channel");
    await user.clear(field);
    await user.type(field, "81277403928546100l");

    expect(screen.getByText(/This one ends in a letter\./)).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
  });

  it("leaves the Test in the tab order and says why it cannot run (D36)", async () => {
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Channel");
    await user.clear(field);
    await user.type(field, "81277403928546100l");

    const test = screen.getByRole("button", { name: "Send a test message" });
    expect(test).toHaveAttribute("aria-disabled", "true");
    expect(test).not.toBeDisabled();
    expect(screen.getByText("Fix the channel ID first.")).toBeInTheDocument();

    await user.click(test);
    expect(api.testCampaignDiscord).not.toHaveBeenCalled();
  });

  it("says why there is nothing to test when there is no channel at all", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.clear(await screen.findByLabelText("Channel"));
    expect(screen.getByText("There’s no channel to send to yet.")).toBeInTheDocument();
  });

  it("refuses a server name in the server box, which is an ID (CA-056)", () => {
    expect(guildIdError("Amberwake & Friends")).toBe(
      "A server ID is digits and nothing else, not the server’s name.",
    );
    expect(guildIdError(GUILD)).toBeNull();
    expect(guildIdError("")).toBeNull();
  });
});

describe("Discord · testing the channel (CA-058, EX-038)", () => {
  it("says it is sending, then that it went", async () => {
    const user = userEvent.setup();
    let release;
    api.testCampaignDiscord.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve({ ok: true });
      }),
    );
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Send a test message" }));
    expect(await screen.findByText("Sending…")).toBeInTheDocument();

    release();
    expect(
      await screen.findByText(/Wayside Table sent the test\. Check the channel you chose\./),
    ).toBeInTheDocument();
  });

  it("gives the bot's own reason when it cannot see the channel", async () => {
    const user = userEvent.setup();
    api.testCampaignDiscord.mockResolvedValue({
      ok: false,
      error: "The bot cannot see that channel. Give the Wayside Table role access to it, then try again.",
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Send a test message" }));
    expect(
      await screen.findByText(/The bot cannot see that channel\./),
    ).toBeInTheDocument();
  });

  it("re-reads the campaign afterwards, so the SH-8 banner agrees (EX-038)", async () => {
    const user = userEvent.setup();
    api.testCampaignDiscord.mockResolvedValue({ ok: false, error: "Unknown channel." });
    renderPage();

    await screen.findByLabelText("Channel");
    const before = api.fetchCampaign.mock.calls.length;
    await user.click(screen.getByRole("button", { name: "Send a test message" }));

    await waitFor(() => expect(api.fetchCampaign.mock.calls.length).toBeGreaterThan(before));
  });

  // J1 found this in a real browser (#729): the re-read above used to take the
  // section back through "Loading…", which unmounted the form and drew a fresh
  // one from the stored campaign — so a test of an unsaved channel wiped the
  // channel, and the verdict with it, a moment after it was given.
  it("keeps what was typed, and the verdict, once the re-read has landed", async () => {
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Channel");
    await user.clear(field);
    await user.type(field, "999888777666555444");

    // The re-read takes as long as a real request does. Resolved at once, it
    // lands in the same render as its own start and the fault never shows.
    let land;
    api.fetchCampaign.mockImplementation(
      () =>
        new Promise((resolve) => {
          land = () => resolve(campaign());
        }),
    );
    await user.click(screen.getByRole("button", { name: "Send a test message" }));
    await waitFor(() => expect(land).toBeTypeOf("function"));

    // While it is on the wire, the form is still the form…
    expect(screen.getByLabelText("Channel")).toHaveValue("999888777666555444");

    // …and once it has landed, the verdict is drawn and nothing was undone.
    await act(async () => land());
    expect(screen.getByLabelText("Channel")).toHaveValue("999888777666555444");
    expect(screen.getByText(/Wayside Table sent the test\. Check the channel you chose\./)).toBeInTheDocument();
  });

  it("tests what is typed, not only what is stored", async () => {
    const user = userEvent.setup();
    renderPage();

    const field = await screen.findByLabelText("Channel");
    await user.clear(field);
    await user.type(field, "999888777666555444");
    await user.click(screen.getByRole("button", { name: "Send a test message" }));

    await waitFor(() => expect(api.testCampaignDiscord).toHaveBeenCalled());
    expect(api.testCampaignDiscord).toHaveBeenCalledWith(
      CAMPAIGN,
      expect.objectContaining({ target: "channel", channel_id: "999888777666555444" }),
    );
  });

  it("drops the verdict as soon as the field it described is edited", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Send a test message" }));
    await screen.findByText(/Wayside Table sent the test/);

    await user.type(screen.getByLabelText("Channel"), "1");
    expect(screen.queryByText(/Wayside Table sent the test/)).toBeNull();
  });
});

describe("Discord · the webhook (CA-055)", () => {
  it("tests the stored one without being retyped", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test the webhook" }));
    await waitFor(() => expect(api.testCampaignDiscord).toHaveBeenCalled());
    expect(api.testCampaignDiscord).toHaveBeenCalledWith(
      CAMPAIGN,
      expect.objectContaining({ target: "webhook", webhook_url: null }),
    );
  });

  it("says Discord no longer knows it, in Discord's words", async () => {
    const user = userEvent.setup();
    api.testCampaignDiscord.mockResolvedValue({
      ok: false,
      error: "Discord says this webhook does not exist. It may have been deleted there.",
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Test the webhook" }));
    expect(
      await screen.findByText(/Discord says this webhook does not exist\./),
    ).toBeInTheDocument();
  });

  it("has nothing to test when none is set, and says so rather than going dead (D36)", async () => {
    api.fetchCampaign.mockResolvedValue(campaign({ discord_webhook_url: null }));
    renderPage();

    await screen.findByLabelText(/^Webhook/);
    const test = screen.getByRole("button", { name: "Test the webhook" });
    expect(test).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("There’s no webhook to test yet.")).toBeInTheDocument();
    // Nothing to remove either, so no Remove button at all.
    expect(screen.queryByRole("button", { name: "Remove the webhook" })).toBeNull();
  });

  it("removes one on Save, and can be changed back before then", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove the webhook" }));
    expect(screen.getByLabelText(/^Webhook/)).toHaveAttribute(
      "placeholder",
      "Removed when you save",
    );

    await user.click(screen.getByRole("button", { name: "Keep the webhook" }));
    expect(screen.getByLabelText(/^Webhook/)).toHaveAttribute(
      "placeholder",
      "A webhook is set: leave blank to keep it",
    );
  });
});

describe("Discord · saving (CA-061)", () => {
  it("leaves an untouched webhook out of the body entirely", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("radio", { name: "Every vote" }));
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    const [, body] = api.updateCampaign.mock.calls[0];
    expect(body).toEqual({
      guild_id: GUILD,
      notification_channel_id: CHANNEL,
      vote_notification_mode: "each_vote",
      voice_channel_id: null,
    });
    expect(Object.keys(body)).not.toContain("discord_webhook_url");
  });

  it("sends null for the vote mode when it is Never", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("radio", { name: "Never" }));
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1].vote_notification_mode).toBeNull();
  });

  it("sends a null webhook only when the GM asked for it to go", async () => {
    const user = userEvent.setup();
    api.updateCampaign.mockResolvedValue(campaign({ discord_webhook_url: null }));
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Remove the webhook" }));
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1].discord_webhook_url).toBeNull();
  });

  it("sends a typed webhook as itself", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.type(
      await screen.findByLabelText(/^Webhook/),
      "https://discord.com/api/webhooks/2/zzz",
    );
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));

    await waitFor(() => expect(api.updateCampaign).toHaveBeenCalled());
    expect(api.updateCampaign.mock.calls[0][1].discord_webhook_url).toBe(
      "https://discord.com/api/webhooks/2/zzz",
    );
  });

  it("says it is saving, then that it saved", async () => {
    const user = userEvent.setup();
    let release;
    api.updateCampaign.mockReturnValue(
      new Promise((resolve) => {
        release = () => resolve(campaign());
      }),
    );
    renderPage();

    await user.click(await screen.findByRole("radio", { name: "Never" }));
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));
    expect(await screen.findByRole("button", { name: /Saving…/ })).toHaveAttribute(
      "aria-busy",
      "true",
    );

    // The re-read after a save takes as long as a real request (see "keeps
    // what was typed" above for why that matters to the test).
    let land;
    api.fetchCampaign.mockImplementation(
      () =>
        new Promise((resolve) => {
          land = () => resolve(campaign());
        }),
    );
    release();
    await waitFor(() => expect(land).toBeTypeOf("function"));
    await act(async () => land());
    // "Saved" once the campaign has been re-read behind it (J1, #729): it used
    // to be taken down with the form the re-read replaced, before it was seen.
    expect(await screen.findByText("Wayside Table saved the Discord settings")).toBeInTheDocument();
    await act(async () => {});
    expect(screen.getByText("Wayside Table saved the Discord settings")).toBeInTheDocument();
  });

  it("says it was not saved, and keeps what was typed", async () => {
    const user = userEvent.setup();
    api.updateCampaign.mockRejectedValue(broke());
    renderPage();

    const field = await screen.findByLabelText("Channel");
    await user.clear(field);
    await user.type(field, "999888777666555444");
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));

    // A 500's own words never reach the page (SH-7, CA-003); the plain sentence does.
    expect(await screen.findByText(/Wayside Table couldn’t save the Discord settings\./)).toBeInTheDocument();
    expect(screen.queryByText(/Server error/)).toBeNull();
    expect(screen.getByLabelText("Channel")).toHaveValue("999888777666555444");
  });

  it("puts everything back on Cancel", async () => {
    const user = userEvent.setup();
    renderPage();

    await user.type(await screen.findByLabelText("Channel"), "9");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByLabelText("Channel")).toHaveValue(CHANNEL);
  });
});

describe("Discord · the campaign itself would not load", () => {
  it("says nothing has been changed, and offers another go", async () => {
    api.fetchCampaign.mockRejectedValue(broke());
    renderPage();

    const banner = (await screen.findByText("Wayside Table couldn’t load this campaign")).closest(
      ".banner",
    );
    expect(within(banner).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("Discord · the three pickers (D226)", () => {
  it("keeps typing IDs while the bot hasn't answered yet, and says to link", async () => {
    renderPage();

    expect(await screen.findByLabelText("Server")).toHaveValue(GUILD);
    expect(screen.getByText(/Link your Discord to pick from a list/)).toBeInTheDocument();
  });

  it("offers a picker once this GM's own linked Discord lists a server", async () => {
    api.fetchDiscordGuilds.mockResolvedValue({
      linked: true,
      guilds: [
        { id: GUILD, name: "Amberwake & Friends", member_count: 6 },
        { id: "222", name: "Hollow & Ash table", member_count: 4 },
      ],
    });
    api.fetchDiscordChannels.mockResolvedValue({
      linked: true,
      text_channels: [{ id: CHANNEL, name: "the-accord" }, { id: "999", name: "general" }],
      voice_channels: [{ id: "20", name: "The Accord (voice)" }],
    });
    renderPage();

    await waitFor(() => expect(screen.getByLabelText("Server").tagName).toBe("SELECT"));
    expect(screen.getByLabelText("Server")).toHaveValue(GUILD);

    // Channels are asked for the already-selected server on open.
    await waitFor(() => expect(api.fetchDiscordChannels).toHaveBeenCalledWith(CAMPAIGN, GUILD));
    await waitFor(() => expect(screen.getByLabelText("Channel")).toHaveValue(CHANNEL));
    expect(screen.getByLabelText("Voice channel")).toHaveValue("");
  });

  it("re-asks the bot for channels when a different server is chosen", async () => {
    const user = userEvent.setup();
    api.fetchDiscordGuilds.mockResolvedValue({
      linked: true,
      guilds: [
        { id: GUILD, name: "Amberwake & Friends", member_count: 6 },
        { id: "222", name: "Hollow & Ash table", member_count: 4 },
      ],
    });
    api.fetchDiscordChannels.mockResolvedValue({
      linked: true,
      text_channels: [{ id: CHANNEL, name: "the-accord" }],
      voice_channels: [],
    });
    renderPage();

    await waitFor(() => expect(screen.getByLabelText("Server").tagName).toBe("SELECT"));
    await waitFor(() => expect(api.fetchDiscordChannels).toHaveBeenCalledWith(CAMPAIGN, GUILD));
    await user.selectOptions(screen.getByLabelText("Server"), "222");

    await waitFor(() => expect(api.fetchDiscordChannels).toHaveBeenCalledWith(CAMPAIGN, "222"));
  });

  it("says so, and keeps the stored id selectable, when the saved server is gone (IS-458)", async () => {
    api.fetchDiscordGuilds.mockResolvedValue({
      linked: true,
      guilds: [{ id: "222", name: "Hollow & Ash table", member_count: 4 }],
    });
    renderPage();

    await waitFor(() => expect(screen.getByLabelText("Server").tagName).toBe("SELECT"));
    expect(screen.getByLabelText("Server")).toHaveValue(GUILD);
    expect(screen.getByText(/The bot can’t see that server anymore/)).toBeInTheDocument();
  });

  it("falls back to typed IDs when the bot has none of this GM's servers (IS-458)", async () => {
    api.fetchDiscordGuilds.mockResolvedValue({ linked: true, guilds: [] });
    renderPage();

    expect(
      await screen.findByText("The bot isn’t in any of your Discord servers"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Server").tagName).toBe("INPUT");
  });

  it("falls back to typed IDs, with a retry, when the bot can't be reached", async () => {
    api.fetchDiscordGuilds.mockRejectedValue(new Error("boom"));
    renderPage();

    expect(
      await screen.findByText(/Wayside Table couldn’t get your server list from the bot/),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Server").tagName).toBe("INPUT");
  });

  it("lets a linked GM type IDs anyway, and back again", async () => {
    const user = userEvent.setup();
    api.fetchDiscordGuilds.mockResolvedValue({
      linked: true,
      guilds: [{ id: GUILD, name: "Amberwake & Friends", member_count: 6 }],
    });
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Type IDs instead" }));
    expect(screen.getByLabelText("Server").tagName).toBe("INPUT");

    await user.click(screen.getByRole("button", { name: "Choose from a list instead" }));
    expect(await screen.findByLabelText("Server")).toHaveValue(GUILD);
    expect(screen.getByLabelText("Server").tagName).toBe("SELECT");
  });

  it("never asks the bot about a Discord id — only campaignId reaches the client call", async () => {
    api.fetchDiscordGuilds.mockResolvedValue({ linked: true, guilds: [] });
    renderPage();

    await screen.findByText("The bot isn’t in any of your Discord servers");
    expect(api.fetchDiscordGuilds).toHaveBeenCalledWith(CAMPAIGN);
  });
});

describe("when the bot can’t list the channels (#1681)", () => {
  it("still lets the IDs be typed", async () => {
    api.fetchDiscordGuilds.mockResolvedValue({
      linked: true,
      guilds: [{ id: GUILD, name: "Amberwake & Friends", member_count: 6 }],
    });
    api.fetchDiscordChannels.mockRejectedValue(broke());
    api.fetchCampaign.mockResolvedValue(campaign({ discord_guild_id: GUILD, discord_channel_id: CHANNEL }));
    renderPage();

    expect(await screen.findByText(/Type the IDs below, or try again/)).toBeVisible();
    expect(screen.getByLabelText("Channel")).toBeEnabled();
  });
});

describe("typing while a save is on its way (#1682)", () => {
  it("keeps what was typed after Save was pressed", async () => {
    let finish;
    api.updateCampaign.mockImplementation(
      (_id, body) =>
        new Promise((resolve) => {
          finish = () => resolve(campaign(body));
        }),
    );
    const user = userEvent.setup();
    renderPage();

    const box = await screen.findByLabelText("Channel");
    await user.clear(box);
    await user.type(box, "123456789012345678");
    await user.click(screen.getByRole("button", { name: "Save Discord settings" }));
    await waitFor(() => expect(finish).toBeTruthy());
    await user.type(box, "9");
    await act(async () => finish());

    expect(screen.getByLabelText("Channel")).toHaveValue("1234567890123456789");
  });
});
