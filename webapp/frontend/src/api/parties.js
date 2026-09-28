/**
 * The party's API client (lane 8 PR 3, #734): parties and who has been in
 * them, reputation, and downtime. `webapp/backend/app/routers/parties.py` is
 * the contract.
 */

import { request } from "./client.js";

const campaignBase = (campaignId) => `/api/campaigns/${campaignId}`;

// ── Parties ──────────────────────────────────────────────────────────────

export const fetchParties = (campaignId, options = {}) =>
  request(`${campaignBase(campaignId)}/parties`, options);

export const createParty = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/parties`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateParty = (campaignId, partyId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/parties/${partyId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteParty = (campaignId, partyId, options = {}) =>
  request(`${campaignBase(campaignId)}/parties/${partyId}`, {
    ...options,
    method: "DELETE",
  });

export const addPartyMember = (campaignId, partyId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/parties/${partyId}/members`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updatePartyMember = (campaignId, partyId, memberId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/parties/${partyId}/members/${memberId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

/** Swapped characters / Left / Retired / Died / Captured. */
export const leavePartyMember = (campaignId, partyId, memberId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/parties/${partyId}/members/${memberId}/leave`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

// ── Reputation ───────────────────────────────────────────────────────────

export const fetchReputation = (campaignId, { partyId } = {}, options = {}) =>
  request(
    `${campaignBase(campaignId)}/reputation${partyId ? `?party_id=${partyId}` : ""}`,
    options,
  );

export const recordReputation = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/reputation`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateReputation = (campaignId, changeId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/reputation/${changeId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const deleteReputation = (campaignId, changeId, options = {}) =>
  request(`${campaignBase(campaignId)}/reputation/${changeId}`, {
    ...options,
    method: "DELETE",
  });

export const restoreReputation = (campaignId, changeId, options = {}) =>
  request(`${campaignBase(campaignId)}/reputation/${changeId}/restore`, {
    ...options,
    method: "POST",
  });

// ── Downtime ─────────────────────────────────────────────────────────────

export const fetchDowntime = (campaignId, { sessionId } = {}, options = {}) =>
  request(
    `${campaignBase(campaignId)}/downtime${sessionId ? `?session_id=${sessionId}` : ""}`,
    options,
  );

export const logDowntime = (campaignId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/downtime`, {
    ...options,
    method: "POST",
    body: JSON.stringify(data),
  });

export const updateDowntime = (campaignId, entryId, data, options = {}) =>
  request(`${campaignBase(campaignId)}/downtime/${entryId}`, {
    ...options,
    method: "PATCH",
    body: JSON.stringify(data),
  });

export const approveDowntime = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/downtime/${entryId}/approve`, {
    ...options,
    method: "POST",
  });

export const deleteDowntime = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/downtime/${entryId}`, {
    ...options,
    method: "DELETE",
  });

export const restoreDowntime = (campaignId, entryId, options = {}) =>
  request(`${campaignBase(campaignId)}/downtime/${entryId}/restore`, {
    ...options,
    method: "POST",
  });
