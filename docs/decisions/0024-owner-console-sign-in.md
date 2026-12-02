# 0024 The software owner signs in outside every customer (Owner Console)

- Status: decided, 1 Dec 2026 (Sidharth)
- Context: The MyERP software owner (the "platform-admins" list) used to reach Central by signing in to a customer as one of its users, so the owner's account had to be a user inside a customer. Sidharth uses two Google accounts, one as software owner and one as Owner of his own group, and asked why the owner account should be a user in Apurvam. A fresh production also has no customer yet, and its address answers "Unknown or inactive tenant" until the owner creates one.
- Decision:
  - The **Owner Console** opens at `#/owner` on any MyERP address. Its own Google sign-in (`/api/owner/google/`) checks only that the verified email is on the platform-admins list. No user is created in any customer.
  - Users and sessions live in each customer's database (0007), so the owner's sign-in is a **signed cookie** (`myerp_owner`, Django signing, as long as a session) holding the email. It is checked against the list on every request, so removing an email ends that sign-in. Changes need the CSRF token, as with a session.
  - `/api/owner/` and `/api/v1/central/` are in `MYERP_TENANT_EXEMPT_PATHS`: they work with no customer selected and never read a customer's session. They touch only platform tables, except creating a customer's first Owner inside `use_tenant`.
  - Customer screens no longer show "Central" or say who is a platform admin. The console holds Customers (add, contact, company details, start date), Central Lists and Requests.
- Consequences:
  - Once there is a domain, the console can move to its own address (e.g. `admin.<domain>`), listed on the OAuth client.
  - Usage per customer (PR 2) and KYC documents stored on the platform side (PR 3) build on this console. Plans and billing will count from each customer's start date.
