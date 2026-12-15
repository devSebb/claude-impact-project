# How GREATER handles identity today

This page sums up what QWELL's app specs say about accounts, sign-in, recovery and research answers as of December 2026, so you can design for the real problem. GREATER hasn't launched yet; the beta is planned for January. The specs are working drafts written over several months. In December 2026 QWELL asked for a fix to how answers are stored, and the revised design below is written and awaiting sign-off before the beta. Where a question is still open, this page says so. QWELL will decide those questions, and a good prototype can help it decide.

## What the current design does

In late November 2026 QWELL approved a rebuild of GREATER to its newest design. Where an older spec disagrees with the rebuild plan, the plan wins. The December revision changes where answers live (next section).

- A member signs in by typing an email address and opening a one-time sign-in link sent to it. There are no passwords and no social or phone sign-in. The app's sign-in screen says "we track usage, not identity". The email is used only to sign in and is never shown to other members, partners or sponsors.
- Moving to a new phone means signing in again with the same email. Points, vouches, reward redemptions and which quest steps are done come back, because the server holds them for the account. Profile answers don't come back: they were only ever on the old phone.
- The server holds the account and its activity: a display name; birth month and year, asked to confirm the member is an adult and never displayed; language and reminder settings; a usage-data setting that is off by default; and the member's points history, vouches, reward redemptions, and **which** quest steps they finished. It does not hold **what** they answered.
- Deleting the account works in two steps. The phone first asks the server to delete its research records, by their keys (see below). Then the server deletes the account and everything tied to it. Aggregate statistics are recomputed without that member.
- Several rules carry over from earlier decisions. The app has no analytics, advertising or crash-reporting tools and sends no push notifications; reminders are scheduled on the phone. Location is used on the phone to sort nearby places and is never saved or sent. Maps open in the phone's own maps app. There are no invite codes.
- A proposed rule, not yet signed off, would hide or widen any view that describes other members' attributes when it covers fewer than 5 members. Research counts already follow that floor.

## Where answers live

The rule: the server may know **that** a member finished a step. It never stores **what** they answered next to who they are.

- **Profile answers stay on the phone.** The "Getting to know you" quest asks about identity, interests, values and how the member gets around. Those answers are saved only in the phone's encrypted app storage, filed under the signed-in member. The profile page and any personalization read them there. Logging out or deleting the account erases them, and so does another person signing in on the same phone. When a sign-in simply runs out, they stay with that member and come back when the member signs in again. On iPhones they are kept for that one device only, so they never sync or restore onto another phone.
- **Points without the answers.** When a member finishes a step, the app tells the server only that the step is done. The server pays it once, as before. The answers never travel with that request. The server could only ever check the shape of an answer, so this opens no new way to earn points.
- **Feedback goes to a separate research store.** Beta feedback is sent without the sign-in session. For each quest the phone makes a random key. The server keeps only a one-way hash of it, so later answers for the same quest join one record and the phone can delete that record. A record has no account, session, email, IP address or timestamp. Feedback and profile answers would use different keys, so the two can't be joined.
- **Timing.** The phone holds each submission for a random 1 to 24 hours before sending it. About a minute after records arrive, and again each night, the server rewrites the research records in random order. Without these steps, the time a record arrived and its place in storage would sit next to the member's own recent activity and give them away.
- **Reading it.** Members can't read research records. The team sees counts only, with the 5-floor: an answer given by fewer than 5 records is left out along with its label, and free text is never counted. Counts are of records, not people: research records are sent without the sign-in, so one person could send several. The proposed fix, before public launch, is a one-time anonymous token handed out when a step is paid and spent with the record, so the server can tell a token is genuine without learning whose it is.
- **Not sent for research:** profile answers. If QWELL later wants them for research, the proposal is an opt-in question that is off by default. Until that question exists, the server refuses them.
- **Earlier preview data:** feedback stored before the fix moved to the research store without its accounts and with any free text removed, in random order. Free text could name someone, and a record with no key could never be deleted. Profile answers stored before the fix were deleted, not moved, because nobody agreed to research use.

## Where a link could still appear

- **The hosting provider's request logs.** They record each request's IP address and device type for up to 30 days, and the app's own code can't turn that off. Someone who could read those logs could match a research submission to the same phone's signed-in requests by IP, even though the database can't link them. The random wait weakens a match by time, not a match by IP. The planned fix, before public launch, is a relay in front of the research route (Oblivious HTTP): the relay sees the IP but not the answers, and the server sees the answers but not the IP. Until then, the beta should say that research answers aren't linked to your account in GREATER's database, and that the host keeps network logs for up to 30 days.
- **Free text.** A member can type their own name. The proposal is to ask, under the text box, "Please don't include your name or email".
- **Backups.** Database backups keep research records (still unlinked) and deleted records for as long as the backup is kept.
- **A lost phone.** Research records sent from a lost phone, or before the member logged out, can't be deleted by anyone, the member included, because nobody holds their key any more. They stay as anonymous records.

## The anonymous design in earlier specs

Before the rebuild, the specs described an account with no email at all.

- The phone created an anonymous ID for the member. Points and other activity were credited to that ID only, and never to an email, phone number or IP address.
- The profile page, then called MY INFO, showed the anonymous ID and a recovery code. The app before the rebuild had this card working. Neither the ID nor the code was meant to be shared or used to let anyone in.
- A recoverable username would be built from the member's answers to six questions, so someone who lost their phone could rebuild it from memory.
- The profile page was planned to hold a private survey record where answers could be added but never changed.
- Earlier documents also said member data stayed on the phone and QWELL's server held only anonymous IDs and aggregate research data.

The December revision retires the anonymous ID, the recovery code and the six-question username from the first version of GREATER, because the email account is the way back in. The anonymous ID's job was to be something research answers could hang off without pointing at the person. That job passes to the per-quest research keys, which are made on the phone and never sent with the session.

## Username collisions are an open problem

The first version of GREATER drops the username. Even so, any design that brings back recovery from memory, without an email, meets this problem again. Two members who give the same answers to the six questions would get the same username. The specs list this as a planning gap. A proposal from July 2026, never signed off, would:

- add a 2-digit number in order of registration ("01" for the first person with that base) that the member is told to remember;
- add a fallback recovery question that asks for nothing personal and is stored only as a salted hash;
- return at most 3 candidate accounts during recovery, and lock a device out after 5 attempts in 24 hours, so nobody can list usernames by guessing.

Nobody has settled this. A team that shows a username that can't collide, can be recovered from memory and collects no personal information would hand QWELL something it can use.

## Questions the specs leave open

1. **A way back in without an email.** The revision makes the email the account. An email address is a real-world identifier, so a recovery method that needs none still matters to a member who can't risk having one on file.
2. **Moving profile answers to a new phone.** Today they don't move. A recovery code could come back to protect an encrypted backup of them, so they could move without the server reading them, but that isn't in the first version.
3. **Closing the network gap.** When the relay for research answers arrives, and what members are told until then.
4. **A research copy of profile answers.** Whether to ask at all, and how to word an opt-in that is off by default.
5. **Counting people, not records.** How to stop one person sending many research records without tying any record to an account.

## What this means for your design

- Design for the member in the brief: someone who isn't out, who may share a phone or have it checked by someone else, and who changes phones. For each thing your design stores, ask what it would reveal if the wrong person saw it, whether that's an email, a recovery code, a username or a log line.
- Say exactly what moves to a new phone and what never does.
- Keep survey answers out of the account, the logs and any agent's context, and show how the member still gets credit for answering. The revision above is one way to do that; show where yours is stronger.
- A hosting provider's request logs can record IP addresses even when the app's own code never stores one. If your design promises no persistent IP address, say where one could still appear.

The mock API's two phones, described in [`README.md`](README.md), follow the anonymous design with a recovery code, because that is the harder case to get right. You can build on email sign-in instead if you show what the email reveals and how research answers stay separate.
