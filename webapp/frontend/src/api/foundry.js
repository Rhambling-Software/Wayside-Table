/**
 * Foundry connection API client (#5, #6): the status of the world a campaign
 * is paired with, the one-time pairing code, and taking a pairing away.
 *
 * The wire shapes are `docs/design/foundry-connection.md`, "HTTP". No token is
 * ever in a body; errors are `{detail}`.
 */

import { request } from "./client.js";

const base = (campaignId) => `/api/campaigns/${campaignId}/foundry`;

/** `{world, link, gms, module, can_unpair}`. GM only. */
export const fetchFoundry = (campaignId, options = {}) => request(base(campaignId), options);

/** `{code: "ABCD-EFGH", expires_at}`: valid ten minutes, used once. */
export const makePairingCode = (campaignId, options = {}) =>
  request(`${base(campaignId)}/pairing-code`, { ...options, method: "POST" });

/** Revoke one Foundry GM's pairing. The owner, or whoever paired that GM. */
export const removeFoundryGm = (campaignId, tokenId, options = {}) =>
  request(`${base(campaignId)}/gms/${tokenId}`, { ...options, method: "DELETE" });

/** Unpair the world: every GM's pairing goes. Owner only. */
export const unpairFoundry = (campaignId, options = {}) =>
  request(base(campaignId), { ...options, method: "DELETE" });
