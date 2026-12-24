/** Whether the campaign can post to Discord: a server and a channel (D36). */
export const canDiscord = (campaign) => Boolean(campaign?.guild_id && campaign?.notification_channel_id);
