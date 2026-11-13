// What the connect form says, decided without Foundry so it can be tested.

/**
 * The pairing part of the form. `token` and `campaign` are this user's stored
 * settings. The link state never decides this: a paired GM on standby is still
 * paired.
 *
 * Returns { paired, showCampaign, campaign, notPaired }.
 * - "Paired with <campaign>" whenever there is a token and a campaign name,
 *   whether connected, waiting, connecting or not connected;
 * - "not paired yet" only when there is no token;
 * - a token without a stored name shows neither line (paired, name unknown).
 */
export function pairingView({ token, campaign }) {
  const paired = Boolean(token);
  const name = typeof campaign === "string" ? campaign.trim() : "";
  return {
    paired,
    showCampaign: paired && Boolean(name),
    campaign: name,
    notPaired: !paired,
  };
}

/**
 * The message key to show, or "". The server's own text (state.message) is
 * shown as sent elsewhere. The "unpaired" key comes only from an actual unpair
 * (the link sets it on a 4401, which clears the token), and is never shown
 * while a token is held.
 */
export function messageKeyToShow({ token, state }) {
  if (state?.message) return "";
  const key = state?.messageKey ?? "";
  if (key === "unpaired" && token) return "";
  return key;
}
