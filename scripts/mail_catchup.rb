# Ask Chatwoot to look further back than "yesterday" in every mailbox.
#
# Chatwoot's own fetch runs every minute and searches SINCE yesterday (UTC). After an outage
# longer than that, older mail is never looked at again. This queues Chatwoot's own fetch job
# with a longer window. Mail already on the desk is skipped by Message-ID, so it's safe to repeat.
#
# Run by the mail-catchup service in docker-compose.yml, or by hand:
#   docker compose exec sidekiq bundle exec rails runner - 14 < scripts/mail_catchup.rb
#
# Known limit: Chatwoot remembers a DELETED mail for 2 days only (Imap::DeletedMessageTracker).
# A ticket deleted while its mail is still in INBOX can come back. Resolve instead of deleting.

days = Integer(ARGV[0] || ENV.fetch('MAIL_CATCHUP_DAYS', '7'))
abort "mail catch-up: days must be 1 to 60, got #{days}" unless days.between?(1, 60)

# The fetch job gives up quietly when the every-minute fetch holds the mailbox's lock, so ask
# more than once. A run that finds nothing new does nothing.
minutes = ENV.fetch('MAIL_CATCHUP_RETRY_MINUTES', '0,7,20').split(',').map { |m| Integer(m) }

Channel::Email.where(imap_enabled: true).find_each do |channel|
  if channel.reauthorization_required?
    puts "mail catch-up: inbox #{channel.inbox.id} SKIPPED, it needs a new sign-in"
    next
  end
  minutes.each { |m| Inboxes::FetchImapEmailsJob.set(wait: m.minutes).perform_later(channel, days) }
  puts "mail catch-up: inbox #{channel.inbox.id} queued, #{days} days back"
end
