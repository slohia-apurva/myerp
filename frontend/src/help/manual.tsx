/*
 * The MyERP user manual.
 *
 * Every pull request that adds or changes a screen updates its chapter here,
 * so the manual always matches what people see. Write for the person doing
 * the work: short steps, the words on the screen in quotes, no jargon.
 *
 * `pages` lists the screens a chapter belongs to (see `helpTopicFor` in
 * Help.tsx); the Help link in the top menu opens the chapter for the screen
 * the person is on.
 */
import type { ReactNode } from "react";

export type Chapter = {
  id: string;
  title: string;
  summary: string;
  body: ReactNode;
};

/** A list of fields: what each one on a form is for. */
function Fields({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <table className="help-fields">
      <tbody>
        {rows.map(([name, what]) => (
          <tr key={name}>
            <th>{name}</th>
            <td>{what}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <p className="help-note">{children}</p>;
}

export const MANUAL: Chapter[] = [
  {
    id: "start",
    title: "Getting started",
    summary: "Signing in, finding your way around and saving your work.",
    body: (
      <>
        <h3>Signing in</h3>
        <p>
          Open your company group's MyERP address and click "Sign in with
          Google". Use the Google account for the email address your MyERP admin
          added for you. If MyERP says your email "does not have access", ask
          the admin to add you under Users.
        </p>
        <p>
          To sign out, click "Sign out" at the top right. On a shared computer,
          always sign out when you finish.
        </p>

        <h3>Help on a field</h3>
        <p>
          A small green "i" after a field's name holds a short note on how to
          fill it in. On a computer, rest the mouse on the "i" to read it in a
          dark bubble. On a phone or tablet, tap the "i" to open the note under
          the field, and tap it again to close it. Notes that change with what
          you pick, such as a customer's "Outstanding" or a stock warning,
          always show under the field.
        </p>

        <h3>Picking from a list</h3>
        <p>
          A box with a small down arrow at its right end opens a list. Wherever
          you pick a group, state, currency, credit term, salesman or an
          existing customer or supplier, click the box and start typing: the
          list narrows to what matches (type any part of the name, in any
          order). The closest names come first: a name that is exactly what you
          typed, then names that start with it, then the rest, so a short name
          such as "Service Items" is never hidden under a long list. Use the up
          and down arrow keys and Enter, or click the one you
          want. Press Esc to close the list without changing it. The arrow
          points up and turns green while the list is open, and is faded on a
          box that is locked.
        </p>

        <h3>Adding a missing record from a list</h3>
        <p>
          If what you type in a list of records you keep yourself (customers,
          suppliers, items, units, item groups, brands, credit terms, terms,
          price lists, ledgers, ledger groups, branches, transporters and
          people) is not there, the list offers 'Create "<em>what you typed</em>
          "' at the bottom. A new customer or supplier opens the "Add ledger"
          form under Sundry Debtors or Sundry Creditors; where the list is
          shared by all your companies (an item's "Customer", say), it is added
          in the company you are working in. Click it (or press Enter on it):
          that master's screen opens in a new browser tab with the "Add" form
          open and the name filled in, so nothing on the screen you were filling
          is lost. Fill in the rest and click "Save". The new tab closes by
          itself and the list on your first screen picks the new record. If the
          tab stays open (some browsers keep it), close it yourself; the record
          is still picked.
        </p>
        <Note>
          You see "Create" only if your role may add masters. The new record
          goes through all the usual checks, including "No duplicates" below.
          Lists that the MyERP office keeps for everyone (GST rates, GST units,
          HSN codes, states, countries, PIN codes, carriers) have no "Create";
          ask for a missing one with "Request Addition". Lists that only pick
          from what already exists (bills, batches, bags, bins holding stock,
          report filters) have none either.
        </Note>

        <h3>Where screens open</h3>
        <p>
          Everything you open from a screen opens in the same browser tab:
          "Open", "View", "Edit", "Duplicate", the "New …" and "Add …" buttons,
          the documents under "Create ▾", the links to other entries (for
          example from a sales order to its pick list) and the lines of a
          report. "Close" brings you back to the screen you came
          from, on the same page of the list with the same searches and the same
          row picked. The browser's Back button does the same.
        </p>
        <p>
          A new tab opens only where you need to come back to a half-filled
          form: 'Create "…"' in a list (above), "Set ledgers" in the box that
          lists what is missing on Submit, and "Request Addition". Prints and
          PDFs open in one print tab that is used again each time, and "Download
          PDF" just saves the file. To see two entries side by side, hold Ctrl
          (Cmd on a Mac) while you click "Open": that one opens in a new tab.
        </p>

        <h3>Lists stay up to date</h3>
        <p>
          You can also add a missing record the long way: open its master (for
          example "Masters", "Ledgers", "Add ledger") in another tab or window,
          save it there, and come back. Every screen reads its lists again the
          moment you return to its tab or click into its window, so the new
          record is already in the list when you open it. What you had filled in
          on the form stays as it was. The same happens for records someone else
          added, or ones brought in with "Import from Excel…".
        </p>

        <h3>No duplicates</h3>
        <p>
          MyERP will not save a second record that means the same as one already
          there. Names are compared without capital letters and extra spaces, so
          "Acme Foods " and "ACME Foods" are the same name, and extra spaces are
          taken out when you save. Customers and suppliers, items, units, credit
          terms and roles must differ across the whole group; ledgers, ledger
          groups, branches and transporters must differ within their company. A
          GSTIN or a PAN can belong to one company only, a GSTIN to one customer
          or supplier only (add another address to that party instead), a bank
          account number to one bank ledger of a company, and a barcode to one
          item.
        </p>
        <p>
          When you try, the "Can't save yet" popup (below) says which record is
          already there, for example 'There is already a unit with the name
          "Kilogram".', with a button "Open “Kilogram”" that takes you to it.
          Imports check every row the same way, including two rows of the same
          file.
        </p>

        <h3>When "Save" or "Submit" is refused</h3>
        <p>
          If a form cannot be saved or an entry cannot be submitted (a required
          box is empty, a name is already taken, a line has no rate, there is
          not enough stock), a popup opens over the form. Its heading names the
          button you pressed: "Can't save yet", "Can't submit yet", "Can't
          cancel stock adjustment yet" and so on. It lists each problem on its
          own line: the "Field" (or, on an entry, the "Line") and the
          "Problem". Everything you typed is kept.
        </p>
        <ul>
          <li>
            "Go to field" closes the popup, opens the section or tab that holds
            the field (for an item, say, "General" or "Customer Provided") and
            puts the cursor in it, with a green outline for a moment.
          </li>
          <li>
            "Go to line" (on vouchers, orders and stock entries, for a problem
            that names its line, such as "Line 2: give the rate of … new
            batch") opens the "Items" box if it is folded, scrolls to that line
            and puts the cursor in it, with a green outline for a moment.
          </li>
          <li>
            "Open “…”" (for a name that is already taken) opens the record that
            has it.
          </li>
          <li>"Close", or the Esc key, just closes the popup.</li>
        </ul>
        <p>
          The same message also stays in red on the form until you try again.
          The popup is the same on every screen: masters (items, customers and
          suppliers, ledgers, brands, units, item groups, users, companies,
          branches and the rest), every entry screen (orders, goods receipts,
          bills, invoices, stock adjustments, opening stock, transfers,
          material issues, production entries, payments and the rest) and the
          other buttons that change something, such as "Cancel", "Make Payment"
          or "Email Supplier". A list or report that cannot load shows its
          message in red only, without a popup.
        </p>

        <h3>The "Actions" menu</h3>
        <p>
          Every list, report and master screen has one "Actions ▾" button at the
          top right. Its list is sorted into the same parts on every screen,
          always in this order, each with a green heading and a thin line above
          it: "Print" (print, "Download PDF" and any special print of the
          screen, such as "Summary with Ageing"), "Excel" ("Export All", "Export
          Filtered", "Import from Excel…"), "Email" ("Schedule Email…") and
          "This List" ("Choose Columns…" and the list's own settings). A part
          the screen does not have is left out. A small green picture before
          each line tells print, PDF, Excel and email apart at a glance. A
          greyed line says why in grey at its right, for example "type a search
          first" for "Export Filtered". The "Print ▾" and "Create ▾" buttons on
          an entry keep their short plain list.
        </p>

        <h3>Searching a list</h3>
        <p>
          On the masters lists ("Items", "Units", "Brands", "Credit terms",
          "Price lists", "Terms", "Mail templates", "Batches", "Transporters",
          "HSN codes", "Countries" and "PIN codes", and every entry list and
          report with column searches) there is a search box above each column
          heading, in a light-green strip, saying which column it searches (for
          example "Search Item Code"). Type in one or more of them: the list keeps only
          the lines that match every box (and the search box above the list, if
          you used it too). Words can be in any order and capitals do not
          matter. Click the small cross in a box to empty it. If nothing is
          left, the list says "Nothing matches the column searches." "Print" and
          "Download PDF" under "Actions" print only the lines you can see.
        </p>

        <h3>Choosing the columns of a list</h3>
        <p>
          Every list has "Choose Columns…" under "Actions" at the top right: the
          masters ("Items", "People", "Transporters", "Units", "Brands", "Credit
          terms", "Price lists", "Terms", "Mail templates", "Batches", "BOMs",
          "Insurance policies", "HSN codes", "Countries", "PIN codes",
          "Companies" and "Users") and the lists of entries ("Purchase Order",
          "Goods Receipt", "Purchase Invoice", "Purchase Return", "Debit Note",
          "Sales Order", "Pick List", "Delivery Note", "Sales Invoice", "Credit
          Note", "Manufacturing Order", "Stock Transfer", "Stock Receipt",
          "Stock Delivery", "Own Use" and "TDS Adjustment"), and the reports
          such as "Stock Summary", "Stock Ageing", "Batch Cost", "Purchase
          Register", "Sales Register", "Accounts Payable", "Customer Item Stock
          Report", "Customer Item Summary" and "Lower TDS Certificates", and the
          "Advance Licences" and "EPCG Licences" lists. On the two customer
          reports, Print and Excel follow your columns; the scheduled email to
          the customer keeps every column.
        </p>
        <p>
          Tick the columns you want and untick the rest. Many lists offer more
          than they show at first, for example "Taxable ₹", "Credit Term",
          "Transporter", "Purchaser" and "Made By" on purchase orders, or
          "Salesman", "Customer PO" and "Vehicle No" on sales invoices. Drag a
          line by its ⋮⋮ handle, or use ▲ and ▼, to change the order, then click
          "Save". The first column (the number or name) always shows. Your
          choice is kept under your own sign-in, so it follows you to any
          computer, and other people keep their own. "Reset" goes back to the
          standard columns. A search box follows its column, "Print" and
          "Download PDF" print the columns you chose, and where a list has a
          "Total" line it adds up each amount column you show.
        </p>
        <p>
          Every item picker looks up items as you type: type part of the item's
          name or its item no. The list shows the first 50 that match, so type
          more to narrow it. This is how the entry screens work (purchase and
          sales orders, stock transfers, own use, customer stock receipts and
          deliveries, and the added materials on a manufacturing order) and the
          masters too: "Batches", "BOMs", the rates on a price list or on a
          customer or supplier, the "Products" box of a customer or supplier,
          and the item on "Stock ledger". The "Supplier" and "Buying Agent"
          pickers on purchase orders, purchase invoices and bills, and the
          "Customer" picker on sales orders, work the same way: type part of the
          name, the customer or vendor number, or the GSTIN.
        </p>
        <p>
          As you scroll down a long list, the search box, the column headings
          and the column search boxes stay at the top of the window, just under
          the green title band, so you always see which column is which. The
          tree lists ("Ledger groups", "Ledgers", "Item groups") keep their
          headings at the top too, but fold by level instead of having column
          search boxes.
        </p>

        <h3>The screen</h3>
        <ul>
          <li>
            <strong>Top menu</strong> (white bar): the modules you may use, such
            as Dashboard and Masters. You only see the ones your role allows.
            Click "Masters" to open its groups: "Accounts" (ledger groups,
            ledgers, insurance policies, fixed assets), "Items & Stock" (item
            groups, items, brands, origins, certifications, units, batches,
            quality check lists, BOMs, warehouses), "Pricing &
            Terms" (price lists, credit terms, terms and conditions), "People &
            Transport" (people, transporters), "Mail" (mail templates, reminder
            schedule, collection schedule) "GST & Places" (HSN codes, countries, PIN codes) and
            "ImExp" (advance licences, EPCG licences). Point at a group, or
            click it, to see its list to the right; on a phone the list opens
            under the group. Ledger groups, ledgers, insurance policies, fixed
            assets, warehouses, transporters, advance licences and EPCG licences
            open for the company you are working in. Owners also see "Admin",
            which holds "Company", "Users", "User roles", "Bill Reading" and
            "Reset data". "Help" opens this manual at the page for the screen
            you are on. On a phone the M logo, the company, the bell, "Help" and
            "Sign out" sit on one line, with the menu under them (on two short
            lines). Phone screens use smaller text, buttons and headings so more
            fits on the screen; tapping a field does not zoom in, but you can
            still pinch to zoom. On a phone each row of a list shows as a card:
            the first column in bold, the rest under it with their headings in
            small letters, and the column searches above the list, each under
            its heading. The item lines of an entry show the same way, one card
            per line with the item across the top, so nothing slides sideways.
            Reports keep their columns and slide sideways.
          </li>
          <li>
            <strong>Company</strong> (top right, beside "Help"): the company you
            are working in. Check it before you enter anything. If there are
            several companies, click it to pick another; on a company's screen,
            MyERP then opens the same screen for the company you picked. A
            company added in another tab appears in the list when you come back
            to this tab. Owners also see "Group:" with the name of the group of
            companies the screen works in, so it is clear which group is open.
          </li>
          <li>
            <strong>Green band</strong>: where you are (the small links above
            the title take you back a step), the page title, key facts, and the
            page's main buttons on the right.
          </li>
          <li>
            <strong>Activity</strong> on the right: who changed what on this
            screen, and when (see "Change log").
          </li>
          <li>
            <strong>Tabs</strong> inside the band split a page into sections,
            for example a company's Overview, Branches, Licences and
            certificates, and Modules.
          </li>
        </ul>

        <h3>How quickly screens open</h3>
        <p>
          MyERP sends each screen to your browser the first time you open it, so
          the first time you open a screen in a day it may take a moment and
          show an empty band; after that it opens at once, because your browser
          keeps it. Signing in itself is quick because only the menu and the
          dashboard come first.
        </p>

        <h3>Saving and cancelling</h3>
        <p>
          Every form that adds or changes something has a green "Save" button.
          "Save" only saves: the form stays open, now showing what was saved,
          with "Saved at" and the time beside the buttons, so you can carry on
          changing it. Every time a save goes through, a green "Record Saved"
          note with the record's name pops up at the top of the page for a few
          seconds (click its "✕" to close it sooner). On entry screens it reads
          "Draft Saved" after "Save" and "Submitted" with the new number after
          "Submit". When
          something must be fixed first, the "Can't save yet" message shows
          instead. "Done" on a line inside a form (a unit, an address, a
          contact) only closes that line, so no note shows: press the form's
          "Save" to keep it. A new record stays open as its "Edit" form. When you are
          adding several records one after another (racks, bins, items, parties
          and so on), use "Save &amp; New" instead: it saves the record and opens
          a blank "Add" form straight away, with the record just saved named in
          the band (for example '"Packing Material" saved at 5:55 pm'). Things
          chosen before the form opened, such as the warehouse for a new area,
          stay filled in. "Save &amp; New" is only on forms that add a record,
          not on "Edit" forms. "Close" goes back to the list (anything not yet
          saved is left out). If something
          is missing or wrong, a message says what to fix, and nothing is saved
          until you fix it. A form opened by 'Create "…"' from a list in
          another form is the one exception: its "Save" closes it and hands the
          new record to the form that asked for it.
        </p>

        <h3>Sums in number boxes</h3>
        <p>
          Any box that takes a quantity, rate, amount or percentage can work out
          a sum for you. Type, for example, "26-8.6", "19x26" or "(511.4-20)*2":
          the answer shows in green under the box as you type ("= 17.4"), and
          when you leave the box (Tab, Enter or a click elsewhere) the box keeps
          the answer and the totals follow it. You can use + - * / (or x for
          times) and brackets, and commas such as "1,02,280" are fine. Answers
          keep up to 6 decimals.
        </p>
        <p>
          If a sum is not complete, such as "26-", the box turns red with the
          note "Not a complete sum" and the screen will not save until you
          correct it. Boxes for whole numbers such as PIN codes and days are
          left as typed.
        </p>

        <h3>Duplicating a record</h3>
        <p>
          To make something that is much like an existing record, click
          "Duplicate" beside it (for a ledger, in its panel). The usual form
          opens already filled in, with "(copy)" after the name. Change what
          differs and click "Save": a new record is made and the original is
          left as it was. Nothing is saved until you click "Save". "Duplicate"
          is in its own column at the end of each row, after "Edit".
        </p>
        <h3>Viewing, editing and disabling</h3>
        <p>
          At the end of each row is "Edit" if your role lets you change that
          master, or "View" if you may only look. "View" opens the same form
          with everything locked and no "Save" button; "Close" shuts it. Records
          are never deleted. While you are editing a record, a "Disable" button
          (or "Enable", for one already disabled) sits beside "Save" and
          "Cancel". It asks you to confirm and then takes effect at once,
          without needing "Save". A disabled record stays on the list, greyed,
          and cannot be picked in new entries. The Head office branch cannot be
          disabled.
        </p>
        <ul>
          <li>
            Companies, branches, ledger groups, ledgers, credit terms, users and
            roles all have "Duplicate". For a ledger group it appears on groups
            under another group.
          </li>
          <li>
            Things that must be one of a kind are left blank: a company's short
            code, GSTIN, PAN, CIN and TAN; a branch's GSTIN and default ticks; a
            certificate's number and dates; a ledger's account number; a user's
            email.
          </li>
          <li>
            A duplicated ledger does not copy opening balances or bills.
            Duplicating a customer or supplier makes a new customer or supplier
            with the same GST details, addresses and contacts, and its own
            customer or vendor number.
          </li>
        </ul>

        <h3>Folding lists</h3>
        <p>
          Lists that follow a tree, like ledger groups, have an arrow before
          each row that has rows under it. Click the arrow to fold or unfold.
          "Show levels" with 1, 2, 3 … All folds the whole list to that depth in
          one click. There is no limit to how deep a tree can go; the buttons
          match the deepest level in use. On "Item groups" and "Ledger groups"
          they sit at the right end of the row of search boxes or headings, and
          the number of groups is in the green band under the title. These tree
          lists, "Ledgers" and the "Trial Balance" also have ⇊ "Expand All" (the
          same as "All") and ⇈ "Collapse All" (the same as "1") at the top
          right of the green band.
        </p>
        <p>
          Every other screen whose rows or boxes fold open with ▸ has two
          small icon buttons: ⇊ "Expand All" and ⇈ "Collapse All" (point at
          one to see its name). They always sit at the top right of the green
          band at the top of the page, just before "Actions ▾" or "Print ▾".
          On a report ⇊ opens every row on the page and ⇈ folds them all
          again. Rows also stay open together when you open them one by one
          with ▸. On an entry (a purchase order, a goods receipt…) and on the
          item and party pages ⇊ opens every
          box, such as "Ledger Posting", "Stock Entries" and "Connections", and
          ⇈ folds each box to its title and one-line summary. Greyed-out boxes
          that do not apply stay shut. On the item, ledger and party forms, ⇊
          opens every section; they then fold one by one, and ⇈ goes back to
          one section at a time.
        </p>
        <p>
          On a computer, the "Show" box at the top of every report (the dates
          and choices that decide what the report shows) reads on one line:
          "Show" at the left, then each label beside its own box, such as "As
          On" and the date. Reports with many choices use as few lines as fit.
          On a phone the box keeps one choice under the other.
        </p>

        <h3>Dashboard</h3>
        <p>
          The "Dashboard" is the first screen after you sign in, and the first
          item in the top menu. It shows the company picked at the top right:
          how many ledgers, customers, suppliers and branches it has, and a list
          headed "Needs your attention" for things to fix, such as opening
          balances that do not balance or a licence or certificate that is
          expired or due for renewal within 90 days, or a customer's or
          supplier's document that has lapsed or soon will. The buttons under
          "Go to" open the company's ledgers, ledger groups, the credit terms,
          and the list of all companies. Change the company at the top right to
          see another one.
        </p>
        <h3>Owner home page</h3>
        <p>
          An Owner starts on the "Owner" page of the Dashboard: the whole
          business on one page, with everyone's entries. "Sales" and "Purchase"
          beside it open those pages with everyone's entries too, and "Overview"
          keeps the company's setup at a glance. Pick "This Company" or "All
          Group Companies" at the top right; with all group companies every
          figure, list and chart adds up every company of the group.
        </p>
        <ul>
          <li>
            The buttons "Trial Balance", "Accounts Receivable", "Accounts
            Payable", "Stock Summary" and "Purchase MIS" open those reports.
          </li>
          <li>
            Six figures: "Sold This Month" (taxable value less credit notes,
            with last month and the change on the same days last year), "Bought
            This Month", "Customers Owe" (with what is overdue and how many
            customers are over 60 days late), "We Owe Suppliers" (with what is
            overdue and how many MSME suppliers are late), "Stock Value" (at
            cost today) and "Cash and Bank" (every cash and bank ledger today).
          </li>
          <li>
            "Departments Today" gives one line each for Sales, Purchase,
            Warehouse and Manufacturing: what needs doing and what is late
            (the Warehouse line counts the pick lists "picked, not
            despatched"); "Open Sales" and "Open Purchase" open those pages.
          </li>
          <li>
            "Needs Your Attention (Owner)" lists only what needs doing: "Pending
            Despatch" (pick lists picked with no delivery note; its button opens
            the Pending Despatch report), orders On Hold, customers or suppliers On Hold or To Call, customers over
            60 days overdue, bills not in GSTR-2B, licences or certificates
            lapsing within 90 days, items without a brand, and opening balances
            that do not balance. Each line's button opens the screen that holds
            it.
          </li>
          <li>
            Below: "Sales and Purchases by Month" (lines for the last four
            months; a hollow dot is a month not yet over), "Money Owed by Age"
            (what customers owe beside what we owe, by days overdue), "This
            Month by Item Group" (with the gross margin on sales), "Top
            Customers This Month" (with overdue and salesman), "Top Suppliers
            This Month" (with on-time share and grade) and "People This Month"
            (entries each person submitted and the value they invoiced).
          </li>
        </ul>
        <h3>Purchase home page</h3>
        <p>
          Anyone whose role works in purchase starts on the "Purchase" page of
          the Dashboard; an Owner starts on "Overview" and clicks "Purchase"
          beside it. Goods receipts are not made here: they belong to the stock
          keeper at the warehouse.
        </p>
        <ul>
          <li>
            The buttons "New Purchase Order", "New Purchase Invoice", "Stock
            Check" and "Purchase MIS" open those screens. Only your own orders
            are counted: those whose Purchaser is linked to you in Masters ›
            People, that you made, or that were shared with you ("Share With" on
            the entry); an Owner sees everyone's. "All branches" can be changed
            to one branch.
          </li>
          <li>
            Six figures for today: "Goods Due Today" (with the lines already
            late), "Late Orders" (and how many items run out before the goods
            come), "Receipts to Bill", "To Recover" (billed above the order rate
            this financial year, no debit note yet), "To Pay This Week" (with
            what is overdue and how many MSME suppliers) and "Bought This Month"
            (with last month).
          </li>
          <li>
            "To Do" lists only what needs doing: draft orders to check and
            submit, drafts Stock Check made in the last day, items to reorder
            now, late orders with no reminder in 7 days, goods received over 7
            days ago with no bill, bill lines above the order rate, goods sent
            back with no debit note, bills not in GSTR-2B, suppliers on hold or
            to call, and supplier documents lapsing within 30 days. Each line's
            button opens the list or report that holds the work.
          </li>
          <li>
            Below: "Goods Due: Late, Today and Next 7 Days" (click an order to
            open it), "Payments Due This Week" (the biggest payees), "Price
            Watch" (average rates that moved over 5% in the last 30 days),
            "Purchases by Month" for the last four months, your "Latest Notices"
            and "My Suppliers This Month" with their on-time share and grade.
            Each box's link opens its report.
          </li>
        </ul>
        <h3>Sales home page</h3>
        <p>
          Anyone whose role works in sales starts on the "Sales" page of the
          Dashboard; an Owner starts on "Overview" and clicks "Sales" beside it.
          Only your own entries are counted: sales orders whose Salesman is
          linked to you in Masters › People, that you made or that were shared
          with you ("Share With" on the entry), with their pick lists, delivery
          notes and invoices, and the bills of customers you are the salesman
          of. An Owner sees everyone's. If you are not linked to a salesman, a
          note says so and only the entries you made are counted. Picking and
          despatch are done by the stock keeper.
        </p>
        <ul>
          <li>
            The buttons "New Sales Order", "Sales Invoices", "Accounts
            Receivable" and "Stock Summary" open those screens. "All branches"
            can be changed to one branch.
          </li>
          <li>
            Seven figures for today: "To Despatch Today" (orders whose Delivery By
            is today, their value and how many are picked), "Late Orders" (past
            Delivery By, not all sent), "Waiting for Stock" (open orders with
            lines on no pick list), "Part Delivered" (orders with part sent and
            a balance still to go, and that balance's value), "Delivered, Not Billed" (delivery notes with no
            invoice), "To Collect This Week" (bills due by Sunday, with what is
            overdue) and "Sold This Month" (taxable value less credit notes,
            with last month).
          </li>
          <li>
            "To Do" lists only what needs doing: draft sales orders, orders On
            Hold, pick lists picked with no delivery note, delivery notes
            waiting for an invoice, invoices waiting for their e-invoice (IRN),
            draft invoices (Bill and Hold ones too) and customers with bills
            overdue more than 30 days. Each line's button opens the list that
            holds the work.
          </li>
          <li>
            Below: "Orders Due: Late, Today and Next 7 Days" (each line marked
            "Waiting for Stock", "To Pick", "Picked" or "Balance Picked" (the
            rest of a part-delivered order, kept on a picked list for its next
            delivery note), with "Late · " in red in front once its Delivery By
            has passed; a part-delivered order shows "Part delivered" and "of"
            the quantity ordered; click an order to open it, or "Pending Sales
            Orders" for the full list), "Collections Due This Week" (the biggest customers to
            collect from), "Sales by Month" for the last four months, "This
            Month by Item Group" (a pie of the main item groups), "Shipments On
            The Way" (open shipments, delayed ones first, and those delivered in
            the last 3 days), "My Customers This Month" (sold, orders and
            overdue) and your "Latest Notices".
          </li>
        </ul>
        <h3>Warehouse home page</h3>
        <p>
          The stock keeper starts on the "Warehouse" page of the Dashboard;
          others who may see stock click "Warehouse" beside their other pages.
          It counts the stores picked for you in Masters › People ("Stores
          Looked After", shown once "Stores" is ticked), plus the entries you
          made or that were shared with you ("Share With" on the entry). An
          Owner sees every store. With more than one store, the picker at the
          top right shows one store or all of them.
        </p>
        <ul>
          <li>
            The buttons "New Goods Receipt", "Scan Picking", "New Stock
            Transfer", "Stock Summary" and "Racks and Bins" open those screens.
            Goods receipts are made here, not on the Purchase page.
          </li>
          <li>
            Six figures for today: "Goods Coming Today" (purchase order lines
            due today or already late), "To Pick" (open pick lists, with those
            due today), "Pending Despatch" (picked, no delivery note yet), "Transfers
            Arriving" (stock transfers on the way, with their bags), "MO
            Materials to Pick" (open manufacturing orders whose materials are
            not all issued) and "Batches Expiring" (within 30 days, with how
            many are in Quarantine).
          </li>
          <li>
            "To Do" lists only what needs doing, one short line each: draft
            goods receipts, pick lists to pick, "Pending Despatch" (pick lists
            picked with no delivery note), transfers to receive or to send,
            MOs waiting for materials, customer goods drafts and batches in
            Quarantine for over 7 days. Each line's button opens the list that
            holds the work.
          </li>
          <li>
            In "Pick Lists for Despatch" a picked pick list has "Make Delivery
            Note", or "Open Saved Draft" when a draft delivery note is already
            saved.
          </li>
          <li>
            Below: "Goods Coming In: Late, Today and Next 3 Days" ("Receive"
            opens a new goods receipt for the order, or "Open Saved Draft" when
            one is saved), "Pick Lists for Despatch" (sales pick lists only),
            "Pick Lists for Internal Transfer" (materials to pick for
            manufacturing orders still short of them, kept apart so different
            people can take despatch and production: how many lines are short, "Start By",
            "Picked" or "To Pick", and "Material Issue", or "Open Saved Draft"
            when a draft issue is saved), "Transfers and Customer Goods",
            "Bags In and Out, Last 7 Days" (green in, gold out; today lighter),
            "Stock in My Stores by Item Group" (a pie of bags in stock by main
            item group) and "Batches Expiring or Held" (click a batch to trace
            it).
          </li>
        </ul>
        <h3>Manufacturing home page</h3>
        <p>
          Anyone whose role works in production starts on the "Manufacturing"
          page of the Dashboard; others who may see production click
          "Manufacturing" beside their other pages. Only your own orders are
          counted: those whose "Supervisor" is linked to you in Masters ›
          People, that you made or that were shared with you ("Share With" on
          the order), and drafts nobody supervises yet (such as those made on a
          sales order's Submit). An Owner sees every order. "All branches" can
          be changed to one branch.
        </p>
        <ul>
          <li>
            The buttons "New Manufacturing Order", "Manufacturing Orders",
            "BOMs", "Stock Check" and "Stock Summary" open those screens.
          </li>
          <li>
            Six figures: "Drafts to Check" (with those made from sales orders),
            "Due This Week", "Late Orders" (past Due Date, not completed),
            "Waiting for Inputs" (open orders whose materials are not all
            picked, how many materials are short and how many orders are
            ready for production) and "In Process" (with
            those not started). "Made This Month" stays grey until Production
            Entry is built.
          </li>
          <li>
            "To Do" lists only what needs doing: drafts to check and submit,
            late orders, orders past their Start Date not started, draft
            purchase orders made for short materials, orders waiting for their
            materials to be picked, and items made here with no active BOM.
          </li>
          <li>
            Below: "Orders Due: Late, Today and Next 7 Days", "Materials Short"
            (what each order still needs beyond its picks, and the purchase
            order, sub-order or transfer the sales order's Submit made for it),
            "Orders by Week", "Open Orders by Status" and your "Latest Notices".
            "Output and Yield This Month" fills in once Material Issue and
            Production Entry are built.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "companies",
    title: "Companies",
    summary:
      "Adding a company and keeping its registration details up to date.",
    body: (
      <>
        <p>
          A company is one legal entity with its own books, GST registration and
          document numbers. Open them from "Admin", then "Company", in the top
          menu (Owners only). A new company starts with a Head office branch,
          the standard ledger groups, a "Cash" ledger and the six fixed system
          ledgers (see "Ledgers").
        </p>

        <h3>Add a company</h3>
        <p>Only an Owner can add a company.</p>
        <ol>
          <li>Go to Admin, then "Company", and click "Add company".</li>
          <li>
            Fill in the details below and tick the modules the company uses.
          </li>
          <li>Click "Save". The company's page opens.</li>
        </ol>
        <Fields
          rows={[
            ["Legal name", "The name as registered."],
            [
              "Short code",
              "Goes in front of document numbers, for example AOL. Leave it blank to use the initials. It cannot be changed later.",
            ],
            [
              "GSTIN",
              "Leave blank if the company is not registered for GST. Typing a GSTIN fills in the PAN and state.",
            ],
            ["PAN", "The company's PAN."],
            ["State", "The state of the registered office."],
            [
              "Type of entity",
              "Proprietorship, partnership, LLP, private or public limited, or one person company.",
            ],
            [
              "CIN / LLPIN",
              "Asked for companies and LLPs registered with the MCA.",
            ],
            ["Date of incorporation, TAN", "TAN is needed for deducting TDS."],
            [
              "Deduct TDS on purchase of goods (194Q)",
              "Tick it when the company's turnover last year was above ₹10 crore. Purchase bills then deduct TDS under 194Q (0.1%) on what a supplier bills for goods above ₹50,00,000 in the year.",
            ],
            [
              "Registered address and contact",
              "Address, PIN, phone, email and a contact person.",
            ],
            ["Financial year starts in", "Usually April."],
            [
              "Books beginning from",
              "The date your opening balances are as at. Blank means the start of the current financial year.",
            ],
            [
              "Use foreign currencies",
              "Tick for exports, imports or EEFC accounts. Ledgers can then be kept in another currency; the books stay in rupees.",
            ],
            [
              "Printing",
              'Tick "Print a small Lord Ganesha image…" to print a small image at the top centre of the first page of every printout: purchase orders, reports and all other prints. "Use our own image…" puts your own PNG or JPG (up to 300 KB) in its place; "Use the standard image" brings the standard one back. The image is saved as soon as it is chosen. When editing a saved company, "Bank Account for Payment" picks one of the company\'s bank ledgers and "UPI ID" takes an ID like apurvam@hdfcbank: sales orders then print a "Payment Details" box with the bank, account number and IFSC (and the bank ledger\'s "SWIFT Code" for overseas customers), and a "Scan to pay" QR code that opens the customer\'s UPI app with the order total filled in.',
            ],
            [
              "Production",
              'Shown when editing a saved company that uses Production. "Pre-Production Cleaning" holds the checks before any production starts, one per line. Each new Manufacturing Order starts with them, followed by the BOM version\'s own "Cleaning" notes, and the "Production Order (Operator Copy)" prints them with "Done", "By" and "Time" boxes and a QC release.',
            ],
            [
              "Attachments",
              'Shown when editing a saved company. Under "Attachment Needed to Submit", tick each entry type (Purchase Order, Goods Receipt, Purchase Invoice) that must have at least one file in its "Attachments" box before it can be submitted. "Save" still keeps a draft without a file; "Submit" without one saves the draft and asks for the file. New entry types join the list unticked as they are built.',
            ],
            [
              "Mail Account",
              'The shared mailbox MyERP sends mail from (mail to suppliers, for example), shown when editing a saved company. Give the "Mailbox Address" (such as purchase@…), a "From Name" and its "App Password". For Google Workspace, sign in to that mailbox, turn on 2-Step Verification, and make an app password under Google Account › Security › App passwords; "Mail Server" smtp.gmail.com and "Port" 587 are filled in already. Click "Save", then "Send Test Mail": a test mail comes to your own address. The password is kept locked and never shown again; leave it blank to keep the saved one. Replies to mail sent from MyERP go to the person who sent it.',
            ],
          ]}
        />

        <h3>The company page</h3>
        <p>
          Click a company's name. The band shows its GSTIN, PAN and state.
          Ledgers and ledger groups are opened from "Admin", then "Company". The
          Overview tab shows:
        </p>
        <ul>
          <li>
            <strong>Opening balance difference</strong>: debit openings minus
            credit openings across all ledgers. It should be zero once every
            opening balance is in.
          </li>
          <li>
            <strong>Next renewal</strong>: the licence or certificate that
            lapses soonest.
          </li>
          <li>
            <strong>Branches</strong>: how many are open.
          </li>
          <li>Registration, address and books details.</li>
        </ul>
        <p>
          To change the details, click "Edit" in the band, make the changes and
          click "Save".
        </p>
      </>
    ),
  },
  {
    id: "branches",
    title: "Branches",
    summary:
      "Offices, factories and warehouses, and which addresses documents pick first.",
    body: (
      <>
        <p>
          A branch is any place the company works from: head office, factory,
          warehouse or shop. Every voucher will carry a branch, so reports can
          be seen branch by branch.
        </p>
        <h3>Add or change a branch</h3>
        <ol>
          <li>Open the company and click the "Branches" tab.</li>
          <li>Click "Add branch", or "Edit" on a branch.</li>
          <li>Fill in the details and click "Save".</li>
        </ol>
        <Fields
          rows={[
            ["Company", "Shown for reference; it cannot be changed here."],
            [
              "Branch Name",
              'Just the branch, without the company\'s name, for example Sankrail-2. Screens show it as typed; prints show "Company (Branch Name)", for example "Apurvam Organics LLP (Sankrail-2)".',
            ],
            ["State", "Where the branch is."],
            [
              "GSTIN",
              "Only if the branch is registered separately in that state.",
            ],
            [
              "Address and contact",
              "Address, PIN, phone, email and contact person.",
            ],
            [
              "Default addresses",
              "Tick Default billing address, Default ship to or Default ship from. Each can be on only one branch; documents pick it first and you can change it on each document. To move a default, tick it on the other branch.",
            ],
            [
              "Stock",
              'Every branch can hold goods, so every branch appears under "Masters", "Warehouses", where you add its racks, bins and areas. Tick "No stock" only for a branch where goods are never stored, such as a sales-only office; it then does not appear there.',
            ],
          ]}
        />
        <p>
          To add or change many branches at once, use "Actions" at the top of
          the Branches tab (see "Import, export and print"). In the file,
          "State" is the state's name, and "Yes" in a default column moves that
          default to the branch.
        </p>
      </>
    ),
  },
  {
    id: "certificates",
    title: "Licences and certificates",
    summary:
      "FSSAI, IEC, Udyam, organic, ISO, LUT and other registrations with renewal dates.",
    body: (
      <>
        <p>
          Keep every registration that has to be renewed here, so the company
          page can show what lapses next. Types include FSSAI, Udyam, IEC,
          organic (NPOP, NOP, EU), ISO, FSSC 22000, LUT, factory licence,
          pollution consent, shop licence and Other.
        </p>
        <h3>Add a certificate</h3>
        <ol>
          <li>
            Open the company and click the "Licences and certificates" tab.
          </li>
          <li>Click "Add certificate".</li>
          <li>
            Choose the type, enter the number, who issued it, the branch (for
            licences issued per premises, or Whole company), valid from and the
            renewal date. Leave the renewal date blank if it does not lapse.
          </li>
          <li>Click "Save".</li>
        </ol>
        <Note>
          When a certificate is renewed, add the new one as a new certificate.
          The old one stays on record. Remember that the IEC must be updated
          every year.
        </Note>
        <p>
          To add or change many at once, use "Actions" at the top of the tab
          (see "Import, export and print"). In the file, "Certificate" is the
          type as in the list, and "Branch" is the branch's name, or empty for
          the whole company.
        </p>
      </>
    ),
  },
  {
    id: "credit-terms",
    title: "Credit terms",
    summary:
      "How customers pay and suppliers are paid: 30 days, full advance, 50% advance and 50% on delivery.",
    body: (
      <>
        <p>
          Credit terms are one list shared by every company in the group. Each
          customer or supplier picks one on its ledger, and sales and purchase
          documents will work out when each part of a bill is due from it. The
          list starts with the usual ones: "Full advance", "50% advance, 50% on
          delivery", "50% advance, 50% before dispatch", "On delivery", and 15,
          30, 45 and 60 days.
        </p>
        <h3>Add credit terms</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Pricing & Terms", then
            "Credit terms".
          </li>
          <li>
            Click "Add credit terms" and give them a "Name", such as "30% advance,
            70% in 15 days". "Notes" sits beside it, on the same row.
          </li>
          <li>
            Fill in one row per part: the share of the bill, when it falls "Due"
            (with the order as an advance, before dispatch, on delivery, or
            after the bill date), and any "Plus days" after that. Click "Add
            part" for another row.
          </li>
          <li>
            The shares must add up to 100%; the total under the rows turns red
            until they do. Click "Save".
          </li>
        </ol>
        <p>
          Credit terms can be changed at any time, also after customers or
          suppliers use them (their parts stay editable).
        </p>
        <p>
          The list shows each term in words and how many parties use it. Click a
          row to see its details and activity in the panels on the right; "Edit"
          and "Duplicate" open the form; "Save" saves and stays, "Close" closes it.
          Credit terms are never deleted: tick "Disabled" in the "Switches"
          panel and "Save" to stop offering them to new parties (untick it to
          bring them back). Parties that already have them keep them.
        </p>
        <p>
          To change many at once, use "Actions" at the top of the screen. See
          the chapter "Import, export and print".
        </p>
      </>
    ),
  },
  {
    id: "terms",
    title: "Terms and conditions",
    summary:
      "Named sets of terms printed on purchase orders, a default for each company, and a supplier's own set.",
    body: (
      <>
        <p>
          A set of terms and conditions is the text printed at the foot of an
          order: delivery, packing, invoices, payment and so on. Each set is for
          "Purchase" or "Sales" (sales documents use them once Sales is built).
          This is one list shared by every company in the group.
        </p>
        <h3>Add a set</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Pricing & Terms", then "Terms
            and conditions".
          </li>
          <li>
            Click "Add terms". Give it a "Name", such as "Purchase - tea", and a
            "Type".
          </li>
          <li>
            Under "Terms", write one term per line (the green "i" beside the
            name says so too). A line ending in ":", such as "Invoices:",
            prints as a heading over the terms below it. The box grows as you
            type.
          </li>
          <li>
            Under "Default For", tick the companies whose new orders should
            start with this set. A company has one default set of each type:
            ticking it here takes it off its old default.
          </li>
          <li>Click "Save".</li>
        </ol>
        <h3>A supplier's own terms</h3>
        <p>
          On a supplier's ledger, pick its "Terms and Conditions" under "GST And
          Credit". Its new purchase orders then start with that set instead of
          the company's default. Leave it empty to use the default.
        </p>
        <p>
          An order keeps its own copy of the text, so changing a set later does
          not change orders already made. Sets are never deleted: tick
          "Disabled" to stop offering one. Once a set is used by a supplier, a
          company or a submitted order, its "Type" cannot change.
        </p>
      </>
    ),
  },
  {
    id: "mail-templates",
    title: "Mail templates",
    summary:
      "The wording of the mails sent to suppliers from a purchase order, shared by every company.",
    body: (
      <>
        <p>
          A mail template holds the "Subject", the "Opening" words above the
          grid of lines and the "Closing" words under it for one kind of mail
          sent from a purchase order. This is one list shared by every company
          in the group. Three come ready-made: "Purchase Order", "Short / Excess
          Supply" and "Reminder for Pending Supply"; change their words as you
          like.
        </p>
        <h3>Add or change a template</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Mail", then "Mail templates".
          </li>
          <li>
            Click "New Mail Template", or "Open" on a line. Give it a "Name",
            such as "Second Reminder (firm)", and pick what it is "Used For".
            That decides which lines the mail shows (the pending lines for a
            reminder, the short or excess lines for "Short / Excess Supply", the
            bills due for "Payment Reminder to Customer") and which document
            "Attach" (on the same row) adds.
          </li>
          <li>
            Write the "Subject", "Opening" and "Closing". The box "Fields You
            Can Use" on the right lists the fields, such as {"{PO No}"},{" "}
            {"{PO Date}"}, {"{Supplier}"}, {"{Days Late}"} and {"{Our Company}"}{" "}
            (the company sending the mail). Type them with the braces; they are
            filled in when the mail is made. A field the template cannot use is
            refused on "Save", so a typing slip never reaches a supplier.
          </li>
          <li>
            Tick "Default for …" under "Switches" to list it first. Each use has
            one default: ticking it takes the tick off the old one.
          </li>
          <li>Click "Save". Changes are kept in "Activity".</li>
        </ol>
        <p>
          "Dear …," and your signature are added by the mail itself. Templates
          are never deleted: tick "Disabled" to stop offering one.
        </p>
      </>
    ),
  },
  {
    id: "reminder-schedule",
    title: "Reminder schedule",
    summary:
      "Automatic reminders to suppliers for purchase orders with goods still to come.",
    body: (
      <>
        <p>
          The reminder schedule sends suppliers a reminder by itself while an
          order still has goods to come. It is one schedule for every company in
          the group, and it starts switched off: tick "Automatic Reminders On"
          under "Switches" and click "Save" to start it.
        </p>
        <h3>Set the steps</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Mail", then "Reminder
            schedule".
          </li>
          <li>
            Under "Steps", each line is one reminder, counted from the order's
            "Expected Delivery": for example "2 days before", "3 days after", "7
            days after". Pick the mail template for each (empty uses the default
            "Reminder for Pending Supply"; make a firmer one under "Mail
            templates"). "Add Step" adds a line and "Remove" takes one off.
          </li>
          <li>
            The "Then" line repeats a reminder "every … days, up to … more
            reminders" after the last step. Put 0 days for no repeats.
          </li>
          <li>
            Under "Sending", pick the hour ("Send At"), whether to skip Sundays
            ("Skip Days") and who gets a copy ("Copy To": the order's purchaser,
            the person who submitted it). With Sundays skipped, Sunday's reminder
            goes on Monday. Click "Save".
          </li>
        </ol>
        <p>
          Each day, from the chosen hour, every order that is "Ordered" or "Part
          received" gets its next reminder once its date has come: one reminder
          a day at most, and none on a day someone already sent one by hand. The
          mail goes to the supplier contacts the order is mailed to, lists only
          the lines still pending, and is written in the order's Activity and
          its "Reminders" box. Reminders stop by themselves when everything is
          received or closed, or the order is cancelled. If a reminder cannot go
          (the company's mail account is not set up, or the supplier has no
          contact with an email), the purchaser gets a bell notice once and it
          is tried again the next day.
        </p>
        <h3>Leave a supplier or an order out</h3>
        <p>
          On a supplier's ledger, tick "No Automatic Reminders" under "Purchaser
          And Transport" (for that company). On one order, tick "No Automatic
          Reminders" in its "Reminders" box.
        </p>
      </>
    ),
  },
  {
    id: "collection-schedule",
    title: "Collection schedule",
    summary:
      "The Collection Agent: payment reminders mailed to customers with money due, by themselves.",
    body: (
      <>
        <p>
          The collection schedule is the Collection Agent. It mails customers
          who owe money a payment reminder by itself, step by step, from a
          friendly note before the due date to a final reminder. It is one
          schedule for every company in the group; each company mails from its
          own mail account. It starts switched off: only the Owner can tick
          "Automatic Collection Mails On" under "Switches" and click "Save".
        </p>
        <h3>Set the steps</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Mail", then "Collection
            schedule".
          </li>
          <li>
            Under "Steps", each line is one mail, counted from the due date of
            the customer's oldest unpaid bill. It starts with "3 days before"
            ("Payment Due Soon"), then "3", "10", "20" and "30 days after"
            ("Payment Reminder", "2nd", "3rd" and "Final"). Pick the mail
            template for each; change the wording under "Mail templates" (use
            "Payment Reminder to Customer"). "Add Step" adds a line and "Remove"
            takes one off.
          </li>
          <li>
            The "Then" line repeats a mail "every … days, up to … more mails"
            after the last step. Put 0 days for no repeats.
          </li>
          <li>
            Under "Sending", pick the hour ("Send At"), the smallest amount worth
            a mail ("Min. Due ₹": a customer owing less, after any advance it
            has with us, gets no mail), whether the salesman gets a copy ("Copy
            To"), and whether to skip Sundays ("Skip Days"). Click "Save".
          </li>
          <li>
            "If Switched On Today" lists the customers of the company picked at
            the top who would get a mail today, with the template, the oldest
            due date, the amount and the address. Nothing is sent from here, so
            check it before switching the mails on.
          </li>
        </ol>
        <h3>What the customer gets</h3>
        <p>
          One mail per customer, never one per bill: every bill due by then,
          with its date, due date, days late and amount, the total, less any
          advance the customer has with us, and the company's bank details. The
          "Outstanding Bills" PDF is attached when the template's "Attach" is
          ticked. It goes to the customer's contacts ticked "Accounts" (else its
          main contact), with a copy to its salesman, and replies go to the
          salesman.
        </p>
        <p>
          A customer gets at most one mail a day, and each step goes only once.
          If a step was missed (the schedule was switched on late, or the
          mailbox was down), only the latest step due goes, not all of them.
          When the oldest bill is paid, the steps count again from the next
          unpaid bill. If a mail cannot go (no mail account, or no contact with
          an email), the salesman (else Accounts) gets a bell notice once and it
          is tried again the next day.
        </p>
        <h3>Leave a customer out</h3>
        <p>
          On a customer's ledger, tick "No Automatic Collection Mails" under
          "Prices, Salesman And Transport" (for that company). No mails go either while
          a customer's reminders are paused, while it has an open promise to
          pay, or for a bill marked disputed (see "Collections").
        </p>
        <h3>Call Today When</h3>
        <p>
          Tick which customers go on the "Call Today" list of Collections: a
          promise to pay was broken; still unpaid a number of days after the
          final reminder; over its credit limit; a slow payer with more than an
          amount overdue; or a reminder mail could not be sent. A customer
          someone logged a call with in the last 7 days stays off the list.
        </p>
        <h3>Suggest Hold</h3>
        <p>
          With "Suggest putting a customer On Hold" ticked, when a customer's
          bill is the given number of days past due (60 to start) the Owner
          gets a bell "Put … on hold?". It opens the customer on Collections,
          where the Owner clicks "Hold" or "Not Now". The agent never holds a
          customer by itself. "Not Now" asks again after 30 days if the bill is
          still unpaid, and the question goes away by itself once nothing is
          that late.
        </p>
        <h3>Salesman's Morning List</h3>
        <p>
          With "Mail each salesman their calls and promises due today" ticked,
          every working day from the hour under "Send At" each salesman gets
          one mail and a bell: "Please call" (their Call Today customers, with
          the contact, the amount overdue and why), "Promised today", and how
          many customers the agent mailed yesterday. Customers with no salesman
          go to Accounts. It is sent even while the automatic customer mails
          are switched off; a salesman with nothing to do that day gets none.
        </p>
      </>
    ),
  },
  {
    id: "collections",
    title: "Collections",
    summary:
      "One worklist of customers with money due: who to call today, promises to pay, reminders sent, disputed bills and paused customers.",
    body: (
      <>
        <p>
          Collections shows every customer that owes money, one line each,
          with what is overdue, the oldest due date, days late, the last
          reminder sent and what to do next. Click "Entry" in the top menu,
          then "Accounts", then "Collections"; or click "Collections" on a
          customer in Accounts Receivable. A salesman sees only their own
          customers.
        </p>
        <p>
          The tiles at the top count "Overdue", "Call Today", "Promised This
          Week", "Mailed Today" and "Collected This Month". The tabs "Call
          Today", "Promised", "Being Reminded", "Disputed", "Paused" and "All"
          sort the customers by what is next for them; "Call Today" says why
          each customer is there.
        </p>
        <h3>Work a customer</h3>
        <ol>
          <li>
            Click a customer. The side panel shows its open bills, any promise
            and the "Collection Activity": calls, promises, mails, disputes and
            pauses, newest first.
          </li>
          <li>
            "Log Call": pick the "Outcome", who you spoke to and notes. For
            "Promised to pay", add one or more parts with "Pay By", "Amount"
            and the bills it is for. No reminder mails go until the last "Pay
            By" date. The day after it, the promise is checked against the
            receipts: "Kept" when the money came, else "Broken", and the
            salesman gets a bell notice and the customer goes on "Call Today".
          </li>
          <li>
            "Mark Disputed": pick a bill, the reason and the amount in dispute.
            That bill leaves the reminder mails until the dispute is cleared,
            by a credit note against it, by the bill being paid, or by "Clear"
            on the dispute.
          </li>
          <li>
            "Pause Reminders": no mails to the customer until a date, with a
            reason; "Resume Reminders" ends it early.
          </li>
          <li>
            "Email Now" sends the customer the reminder for its step at once,
            with the "Outstanding Bills" PDF, from the company's mail account.
          </li>
        </ol>
        <h3>On Hold for overdue payments</h3>
        <p>
          When the Owner is asked "Put … on hold?", the customer's panel shows
          the question with "Hold" and "Not Now". "Hold" puts the customer On
          Hold, the same hold as Party Verification: new sales orders, delivery
          notes and invoices for it can be saved as drafts but not submitted,
          and their screens show a red line saying it is held for overdue
          payments. Receipts go on, and buying from the same party is not
          stopped. When it has paid, the Owner clicks "Lift Hold" on its panel
          (or "Lift Hold…" on the red line).
        </p>
        <p>
          The steps, the mails, the "Call Today When" rules, Suggest Hold and
          the salesman's morning list are set in Masters › Mail › "Collection
          schedule".
        </p>
      </>
    ),
  },
  {
    id: "party-verification",
    title: "Party verification",
    summary:
      "Mail every customer and supplier its own details in Excel to confirm or correct, and chase those who do not reply.",
    body: (
      <>
        <p>
          Party verification checks the details we hold for each customer and
          supplier with the party itself. Each party gets an email from the
          company's own mailbox with an Excel file of its own details. It types
          any corrections in the yellow "Correct Value" column, ticks "Yes,
          checked" and mails the file back. Parties that do not reply are
          reminded, then called, then put on hold until they are verified.
        </p>
        <h3>Send the emails</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Accounts", then "Party
            verification". The list shows the customers and suppliers of the
            company picked at the top right.
          </li>
          <li>
            The boxes at the top count the parties by status: "Not Sent Yet",
            "Sent, Waiting For Reply", "Replied, To Check", "No Reply, To Call",
            "Verified" and "On Hold". Pick one under "Show Only" to list just
            those.
          </li>
          <li>
            Every supplier should have an email and a bank account, and every
            customer an email. The "Email" and "Bank Details" columns show
            "Missing" where one is not there yet (customers need no bank
            account). Tick "Missing Bank Or Email Only" to list just those. A
            supplier can still be saved without them; the verification mail asks
            for them.
          </li>
          <li>
            Tick parties and click "Send Verification Email ▾" › "Send To Ticked
            Parties", or pick "Send To All Not Sent Yet". The first 25 go at
            once; the rest are queued and go out with the hourly run, at most
            "Mails An Hour" (200 unless changed), so the mailbox is not blocked.
          </li>
        </ol>
        <p>
          The mail goes to the party's contacts ticked "Accounting", else its
          primary contact. A party with no email address goes straight to "No
          Reply, To Call". The wording is the "Party Verification" mail template
          ("Masters" › "Mail" › "Mail templates"). The Excel file holds the
          name, GST type, GSTIN, PAN, MSME number, billing address, accounts
          contact and bank account, with the other addresses and contacts on
          sheets of their own. Credit terms, price lists and balances are never
          sent. "Open" on a line, then "Download Excel", gives the same file, to
          send another way. The company's mail account must be set up first, on
          the company screen under "Mail Account".
        </p>
        <h3>Read the returned files</h3>
        <ol>
          <li>
            Save the Excel files attached to the parties' replies from the
            mailbox.
          </li>
          <li>
            On "Party verification", click "Upload Returned Files…" and choose
            them all at once. Each file finds its party by a hidden code, even
            if the party renamed it. "Returned Files Read" lists what happened
            to each file.
          </li>
          <li>
            A file that changes nothing and says "Yes, checked" marks the party
            "Verified" at once. Any other file puts the party in "Replied, To
            Check".
          </li>
          <li>
            Click "Check Reply" on that party (it takes the place of "Open"
            while a reply waits to be checked). "What Changes" lists each change
            with what we have now, what the party says, and a check (for example
            "PIN 411001 is Pune City, Maharashtra"). Untick anything you do not
            want. A change marked ✕ cannot be used: a GSTIN, PAN or GST type
            cannot change once the party is in use (a new registration is a new
            party), and a PIN code must be in the PIN code list. Bank details
            are never ticked to start with: confirm them by phone first.
          </li>
          <li>
            Click "Apply Changes And Mark Verified" (or "Mark Verified Without
            Changes" when nothing is ticked). The changes go through the same
            checks as the party's ledger screen; a new name renames the party
            and its ledgers in every company. "Download Returned File" gives the
            file as the party sent it.
          </li>
        </ol>
        <h3>Reminders, calls and holds</h3>
        <p>
          Counting from the first mail, a reminder goes after 7 days and again
          after 14 days (between 9 am and 7 pm). After 15 days without a reply
          the party moves to "No Reply, To Call", and after 21 days it is put
          "On Hold". An Owner changes these days under "Verification Settings",
          and can untick "Hold By Itself" to hold parties only by hand. A
          verified party is asked again after 12 months ("Verify Again", in months;
          leave it empty for never).
        </p>
        <p>
          Click "Open" on a line to see everything that happened with the party,
          to send its mail on its own ("Send Verification Email", or "Send
          Reminder Now" once sent), and to note a call: pick "Call", fill in
          "Spoke To", "Phone" and "What Was Said", and if the party confirmed
          its details pick "Verified" under "New Status".
          Change the details themselves on the party's ledger. Only an Owner can
          put a party on hold, or mark a party on hold as verified.
        </p>
        <p>
          A status is shared by every company in the group: a party verified
          once is verified for all of them.
        </p>
        <h3>What "On Hold" stops</h3>
        <p>
          While a party is "On Hold", new purchase orders, sales orders, goods
          receipts, delivery notes and purchase or sales invoices for it can be
          saved as drafts but not submitted. Their forms show a red line
          "&lt;party&gt; is On Hold until its details are verified" and "Submit"
          is greyed out; pressed anyway (say, from an older tab) it is refused
          and the draft is kept. Payments, receipts, returns, debit and credit
          notes go on as before. The party's ledger shows the same red line, and
          the supplier and customer pickers on orders show a red "On Hold"
          beside its name.
        </p>
        <p>
          To lift the hold, an Owner clicks "Mark Verified…" on the red line (or
          "Open" on the party in "Party verification"), notes the call and picks
          "Verified" under "New Status". The drafts can then be submitted.
        </p>
      </>
    ),
  },
  {
    id: "price-lists",
    title: "Price lists",
    summary:
      "Rates for selling and buying, with start dates and lower rates for bigger quantities, and a customer's own prices.",
    body: (
      <>
        <p>
          A price list is a named set of rates for items, for selling or for
          buying. Each rate starts on a date, and an item can have a lower rate
          for bigger quantities. This is one list shared by every company in the
          group. Sales and purchase orders take their rates from here, and a
          rate that comes from a price list or a party's own prices is locked on
          the order: it shows grey with a 🔒 and cannot be typed over. To change
          such a rate, change the price list or the party's "Item Prices". The
          item's "MRP" never becomes an order's rate.
        </p>
        <h3>Add a price list</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Pricing & Terms", then "Price
            lists".
          </li>
          <li>
            Click "Add price list". Give it a "Name", such as "Retail 2026", a
            "Type" ("Selling" or "Buying") and, if it is not rupees, the
            "Currency". These sit on one row, with "Notes" across the box below
            them.
          </li>
          <li>
            Under "Prices" click "Add price". Pick the "Item" and one of its
            units, then fill in "From Qty" (it starts at 1), the "Rate" and the
            "From Date". For a lower rate on bigger orders, add another line for
            the same item with a bigger "From Qty". Each new line starts with
            the "From Qty", "From Date" and "Valid Upto" of the line above, so
            you only type them once; change them on any line where they differ.
          </li>
          <li>Click "Save".</li>
        </ol>
        <p>
          Rates are before GST, as GST is added from the item's own rate on the
          bill date. A rate is for the unit shown, so a carton has its own line;
          there is no automatic conversion between units. A new rate is a new
          line with a later date: old lines stay as history. The rate in force
          is the latest one that has started, for the biggest "From Qty" not
          above the quantity ordered. The same item, unit, quantity and date
          cannot appear twice.
        </p>
        <h3>Valid Upto</h3>
        <p>
          A price line can also have a "Valid Upto" date: the last day the rate
          holds. Leave it blank for no end. It cannot be before the "From Date".
          The "Status" column says where each line stands today: "In force",
          "Starts" a later date, "Replaced" by a newer line, or "Expired" in
          red.
        </p>
        <p>
          When the price in force for an order's date is past its "Valid Upto",
          the order's rate shows 0.00, locked, and the line under it reads
          "price expired" with the date in red. It never falls back to another
          price: an expired customer's own price does not drop to the price
          list. The order can be saved as a draft, but "Submit" stops with a
          popup, "Cannot submit: price expired", listing each line with "Go to
          line". Its "Open Price List" button (or "Open Item Prices", for the
          party's own prices) opens it in a new tab, so the order stays as it
          is. Add a new line there with a later "From Date", save, and come back
          to the order: the new rate comes in by itself. A new line takes over
          by itself, so an old line need not be ended by hand. "Valid Upto"
          works the same on a party's own "Item Prices", on "Buying" lists and
          Purchase Orders, and is a column of its own in "Import from Excel…"
          and "Export to Excel".
        </p>
        <h3>A customer's own prices</h3>
        <p>
          When one customer pays a different rate for one item and everything
          else follows the list, give that customer its own price instead of
          changing the list:
        </p>
        <ul>
          <li>
            On the customer's ledger, pick the "Price list" under "GST And
            Credit". It shows only active "Selling" lists.
          </li>
          <li>
            Open the "Item Prices" section of the same ledger and click "Add
            price": item, unit, "From Qty", "Rate" and "From Date", then "Done".
            Click "Save" on the ledger. Each saved price shows as one line
            (item, then unit, from qty and date under it, the rate at the
            right); click "Edit" on a line to change it, or "Remove" inside it
            to drop it.
          </li>
          <li>
            When the customer (or supplier) has items listed on its "Products"
            section, the item picker here offers only those, plus items ticked
            "Offer to all". To price another item, add it to "Products" first.
          </li>
          <li>
            Where a customer has any price of its own for an item, only those
            are used for that item, so add every slab that customer should get;
            for its other items the price list applies.
          </li>
          <li>
            The same lines show on the item, under "Customer Prices", where they
            can also be added, changed and removed: it is one set of data seen
            from both sides. Each saved price shows as one line (the customer,
            then unit, from qty and date under it, the rate at the right);
            "Edit" opens it, "Done" folds it. "Supplier Prices" on the item work
            the same way.
          </li>
        </ul>
        <h3>Suppliers' prices</h3>
        <p>
          Purchase prices work the same way. Make a price list with the type
          "Buying". On a supplier's ledger, the "Price list" box offers only
          "Buying" lists, and its "Item Prices" section holds that supplier's
          own rates (item, unit, "From Qty", "Rate", "From Date"). The item
          shows them under "Supplier Prices", listed by supplier, where they can
          also be changed. Customer and supplier prices are kept apart, so a
          firm that is both has separate sale and purchase rates. When you
          "Duplicate" an item, "Copy supplier prices" under "Supplier Prices" is
          ticked: it copies every line with its quantity slabs and dates (untick
          it to start with none). Customer prices are not copied.
        </p>
        <p>
          The list shows the type, currency, how many prices it has and how many
          customers and suppliers use it. Click a row to see its details and
          activity on the right; "Edit" and "Duplicate" open the form. A price
          list is never deleted: tick "Disabled" in the "Switches" panel and
          "Save" to stop offering it. Once customers use a list, its "Type" and
          "Currency" cannot change. To add or change many prices at once, use
          "Actions" at the top of the screen (see "Import, export and print").
        </p>
      </>
    ),
  },
  {
    id: "items",
    title: "Items",
    summary:
      "The catalogue of products, materials and services, each with its units, sizes, weights and barcodes.",
    body: (
      <>
        <p>
          Items are one catalogue shared by every company in the group. Each
          item gets a number such as ITEM-00001; an item whose "Item Type" is
          "Service" gets one from its own series, such as SER-00001. The list shows the item number,
          name, group, HSN, stock unit and today's GST rate. Click an item and
          its "Item Details" and "Activity" (the change log) show in the panels
          on the right, with "View", "Edit" and "Duplicate" buttons under "Item
          Details".
        </p>
        <p>
          The list shows 25 items at a time, so it opens at once even with
          thousands of items, in name order. Inactive items are hidden: tick
          "Show Inactive Items" under the list to see them too, in A to Z order
          with the others and marked "inactive" (the tick is remembered in this
          browser). Under the list, "Showing 1–25 of 12,457 items" says where
          you are, and "‹ Previous", the page numbers and "Next ›" move between
          pages. To find an item, type in the search boxes above the column
          headings: they look through every item, not just the page you see, and
          the list goes back to page 1. The "Item No" box also finds an item by
          its barcode, and the "Item Group" box by the group's name. Columns
          without a search box (such as "In Stock") cannot be searched. "Print"
          and "Download PDF" under "Actions" print the page you see, in your
          columns; "Export All" gives every item, and "Export Filtered" only the
          items your searches find.
        </p>
        <p>
          To sort the list, click a column heading: the whole list (not just the
          page you see) is sorted by it, A to Z or smallest first, marked ▲.
          Click again for Z to A or largest first, marked ▼. The other headings
          show a grey ⇅. Inactive items sort with the others, and "In Stock" cannot
          be sorted. Your sort is kept under your sign-in.
        </p>
        <p>
          To choose the columns, click "Actions" and "Choose Columns…". Tick the
          fields you want to see (for example "Brand", "Origin",
          "Certifications", "MRP (₹)", "Preferred Supplier" or "Track
          Batches") and untick the rest; drag a line by its
          ⋮⋮ handle, or use ▲ and ▼, to change the order, then click "Save".
          "Item No" and "Item Name" always show. Your choice is kept under your
          own sign-in, so it follows you to any computer, and other people keep
          their own. "Reset" goes back to the standard columns.
        </p>
        <p>
          To set the TDS Section of many items at once, add the "TDS Section"
          column with "Choose Columns…". Type "none" in its search box to see
          the items that have no section yet, or a section ("194Q", "393(1) Sl.
          8(ii)" or "purchase of goods") to see the items under it. Then use
          "Actions", "Export All", fill in the "TDS section" column of the
          "Items" sheet, and bring the file back with "Import from Excel…": each
          item is found by its ID or "Item number" and only what you changed is
          saved (see "Import, export and print"). Type the old number ("194C")
          or the new one ("393(1) Sl. 6(i)"); where one new number covers
          several old sections, such as "393(1) Sl. 6(iii)" for 194J(a), 194J(b)
          and 194J(ba), give the old number. A section not in the list is
          refused, and leaving the cell empty means no section. The "How to
          fill" sheet lists the sections.
        </p>
        <p>
          White-label packs we buy and own but pack for one customer carry that
          customer in "Stock Report Customer" ("Reporting Customer" under
          "General" on the item's form), so the customer's "Customer Item
          Stock Report" lists them. Nothing in buying, costing or sales reads
          it, and a "Customer Provided" item needs none: its own "Customer"
          already counts. To set many items at once, tick them in the box at the
          left of each row (ticks stay as you turn pages; the box in the heading
          ticks the whole page), then "Actions", "Set Stock Report Customer…":
          pick the customer and click "Set for n Items", or "Clear for n Items"
          to take it off. "Customer Provided" items among the ticked ones are
          left as they are. The column "Stock Report Customer" can also be shown
          with "Choose Columns…", searched, and filled in an Excel export
          brought back with "Import from Excel…".
        </p>
        <p>
          To bring your items across from ERPNext, use "Admin", "Migration
          Tools" (see that chapter).
        </p>
        <p>
          People whose role may see stock also get an "In Stock" column: the
          quantity of each item in stock today in the company picked at the top
          right, in its stock unit. Click the figure to open the "Stock Summary"
          of that item, opened down to its batches and the bins they are in. Under "Item
          Details" a "Stock" box shows the quantity and value in each warehouse,
          the batches with their expiry dates, and when the item was last
          received (click the entry number to open it). Its "Bins and batches"
          button opens the same Stock Summary, and "Stock Ledger" lists every
          move of the item in and out. See the chapter "Stock reports".
        </p>
        <p>
          Double-click an item, press Enter, or click "View" under "Item
          Details" to see its own page, which opens in the same tab; "Close"
          brings you back to the list. It has folding sections: "General",
          "Sales", "Purchase", "GST Rates", "Stock And Quality", "Units Of
          Measure", "Customer And Supplier Names" and "Connections". Click a
          section's title bar to open or close it; a closed section still shows
          a line of its main values. "Switches" and "Activity" are in the panels
          on the right. People who may change items also see "Edit" and
          "Duplicate" in the green bar; "Close" brings you back to the list.
        </p>
        <p>
          "Add item", "Edit" and "Duplicate" also open the form in the same tab,
          with the whole width. "Save" saves the item and keeps the form open;
          "Close" brings you back to the list, which refreshes and selects the
          item. If you opened the form from a
          link typed by hand, it shows the list instead.
        </p>
        <h3>Add an item</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then "Items",
            then "Add item". The page is titled "Add item" ("Edit item" when you
            change one) and has "Close" and "Save" in the green bar. Below the
            item name are folding sections: "General", "Purchase", "Sales",
            "Manufacturing", "Customer Provided", "GST Rates", "Stock And
            Planning", "Units Of Measure", "Accounts" and "Connections" (the
            entries that use the item show when you open it from the list; see
            the chapter "Connections"). Click a section's title bar to open it;
            one section is open at a time, the page moves so the opened section
            starts at the top, and a closed one still shows a line of its main
            values.
          </li>
          <li>
            Only the sections the item needs open. A section it does not need is
            a grey bar saying why, for example "Not used: "Allow Purchase" is
            off and nothing is bought". What "General" says decides it:
            "Purchase" opens when the item is bought ("Main Fulfilment"
            "Purchase" or "Purchase for Customer (Bill and Hold)", "Allow
            Purchase" ticked, or a branch that buys it); "Sales" when "Allow
            Sales" is ticked; "Manufacturing" when the item is made ("Main
            Fulfilment" "Manufacture", or a branch that makes it); "Customer
            Provided" when the customer supplies it; "Stock And Planning" when
            "Maintain Stock" is ticked. A Customer Provided item is only
            counted, so its "Purchase", "Sales" and "Accounts" stay grey. A grey
            section keeps whatever it already holds, and opens again as soon as
            its tick or "Main Fulfilment" is set.
          </li>
          <li>
            The large "Item name" at the top is a box you can click and change
            at any time; the "Item number" beside it is given when you save.
            Fields marked with a red * must be filled in. Each field's name is
            on the left of its box; a green "i" after a name shows its help.
            Under "General", choose the "Type" (goods or service), pick the "Item Group" (it must be filled
            in; see the chapter "Item groups"), pick the "HSN code" from the
            list (it must be filled in, and a code that is not in the list is
            refused; its "HSN description" shows beside it; for a service use
            its SAC code), the "Stock Unit" (the unit stock is
            counted in, such as Packet) and the "Brand" (it must be filled in;
            see the chapter "Brands"). For a service that keeps stock (job work,
            where the customer's goods are processed and sent back), two more
            boxes appear: "Delivery HSN" and "Its Description". Pick the HSN
            code of the goods there; it goes on the delivery challan and e-way
            bill, while the "HSN code" above (the service code) goes on the
            invoice and e-invoice. "Delivery Name" is the goods&apos; name
            on the delivery challan and e-way bill: on a new item it fills in
            with the item name as you type it; edit it to the goods&apos; own
            words (as "Assam Black Tea, 100 g packs"). Left blank, the item
            name is used. "Origin" says where the goods come from (Darjeeling,
            Assam…). Items that are not teas keep "Not Applicable", which is
            filled in when the box is left empty (see the chapter "Origins and
            Certifications"). "Notes" sits beside it. "Reporting Customer" is the
            customer whose stock report lists the item (a white-label pack we
            buy and own but pack for one customer); left as "None: our own
            item" for our own items, and not shown on "Customer Provided" items.
          </li>
          <li>
            Under "Certifications", tick each certification the item carries
            ("NPOP Organic", "EU Organic", "NOP Organic", "Fairtrade",
            "Rainforest Alliance" and any added in Masters › Certifications).
            The ticks stay open after the item is in use, since a certification
            can be won or lost.
          </li>
          <li>
            In the "Main Fulfilment" box under "General", pick how a shortage is filled: "Manufacture" if the item is made in-house, "Purchase"
            if it is bought, "Customer Provided" if the customer supplies it, or
            "None". Beside it, under "Used For", untick "Allow Sales" or "Allow
            Purchase" where the item is not sold or bought, and untick "Maintain
            Stock" for an item whose stock is not kept ("Maintain Stock" is
            separate from goods or service: a service can keep stock). The
            "Switches" panel on the right keeps only "Disabled": tick it to stop
            using the item.
          </li>
          <li>
            "Maintain Stock" is the only stock setting, the same for tea,
            spares, oil, packing tape or stationery. Ticked: the item is
            received on a "Goods Receipt" and kept in stock with its value; when
            some is used up, make an "Own Use" (for example once a month after
            counting), which books its cost at FIFO to the item's "Expense
            Account" and leaves the rest in stock. Not ticked: no stock is kept
            and the "Purchase Invoice" books the item straight to its "Expense
            Account".
          </li>
          <li>
            Under "Purchase", pick the "Supplier" (the preferred supplier the
            stock check buys a shortage from, at its Supplier Prices; only
            suppliers are offered), fill in the "Lead Time" (the
            supplier's delivery time, in days), pick the "Buy Unit" (the unit purchase orders start in) and the
            "TDS Section" (the section a purchase of the item deducts TDS under,
            for example "194C" for an Annual Maintenance (AMC); goods usually
            leave it empty, as they go by 194Q when the company deducts it, and
            a service left empty deducts no TDS unless a section is chosen on
            the bill). Write the "Description" suppliers see on
            purchase orders in the wide box (a purchase order line starts with
            it and can change it). On the "Options" line, tick "No Commission to Purchaser" for an item
            on which the purchaser gets no commission. For a service, "Use as
            Purchase Charge" offers it under "Charges" on a purchase order
            (freight, packing, insurance and the like) and "Stock Cost" (add to stock cost:
            ("No", "By Quantity" or "By Value") is how it is spread into the
            cost of the goods); "Reverse Charge" says whether we pay its GST to
            the government instead of the supplier ("Yes, always", "Yes, unless
            the supplier charges GST on his bill" for goods transport, "Yes,
            when the supplier is not a company" for security services; see
            "Reverse charge" in the chapter "Purchase invoices"). Whether its
            GST can be claimed back is the "Not Eligible for GST Input" tick in
            "GST Rates". Below are
            "Supplier Names" (a supplier's own name and code for the item: type
            the supplier in "Add Supplier", pick it, and fill in "Their Item
            Name", "Their Item Code" or both) and "Supplier Prices" (what each
            supplier charges).
          </li>
          <li>
            Under "Sales", pick the "Sales Unit" (for example Carton)
            and write the "Description" customers see on quotations,
            orders and bills in the wide box (both descriptions are plain text;
            on a printed document they show a little smaller, under the item
            name in bold). "Export Text" is the export description for customs
            (see "Export documents"). On the "Options" line, tick "Offer to All" to offer the item to every
            customer and supplier even when theirs has a Products list, and "No
            Commission to Salesman" for an item on which the salesman gets no
            commission. Tick "No Invoice Discount" for an item that never gets
            a customer's "Invoice Discount": on a mixed bill its lines keep their
            full value. For a service, "Use as Sales Charge" offers it under
            "Charges" on a sales order. A traded item we buy for one
            customer, bill to them and keep at our factory as their goods (Bill
            and Hold) gets the "Main Fulfilment" "Purchase for Customer (Bill
            and Hold)". It is bought and planned like any purchased item, and
            "Sales" then shows the "Sale And CA Stock" box: in "CA Item" (the
            customer's own item), which must be filled, pick the customer's own item
            (one whose "Main Fulfilment" is "Customer Provided", with the same
            stock unit, and "Track batches" ticked if this item tracks batches);
            the "Customer" beside it comes from that item and cannot be typed.
            Only these items take a CA Item. We may buy more than the order (say
            200 for an order of 100): only what the order wants is held for the
            customer, the rest stays our own stock for later sale. Once it is
            set, the bag labels and A4 label sheet of a goods receipt carry a
            boxed line "For &lt;customer&gt; · Customer Item &lt;code&gt;" under
            our item, and the Purchase Order, Goods Receipt Note, Bin Sheets and
            Purchase Invoice print "Customer Item &lt;code&gt; (&lt;name&gt;)"
            under the item. The customer's own papers (Sales Order, Delivery
            Challan, Sales Invoice) leave that line out: each item there shows
            its name and code, then its "Sales Description", then "Your Item
            Code &lt;code&gt;" when the customer's code is filled in under
            "Customer Names". Below are "Customer Names" (as "Supplier Names",
            for customers) and "Customer Prices".
          </li>
          <li>
            Under "Manufacturing", the "Pack Details" printed on the Work Order:
            the "Batch No", "Best Before" (a number with "Days" or "Months": a
            manufacturing order adds it to the manufacturing date to work out
            the best-before date; the unit is in "In"), the "MRP ₹" (typing "Rs." or "₹" is fine, only the number is kept)
            and the "USP" (Unit Selling Price, typed as it should print, such as
            "Rs. 1.65/g" or "Rs. 2.00/TB") and the "Retention" (retention sample qty, in the default unit:
            a Manufacturing Order made for a shortage adds it when the item has
            no Max Stock or Min Order Qty). The "BOMs" box below lists the
            item's BOM versions, with "Open" and "New BOM" (see "BOMs"). MRP for
            items we only trade is not kept here.
          </li>
          <li>
            Under "Customer Provided", pick the "Customer": whose goods the item
            is. Each customer's goods have an item of their own, so it is set
            once here and every BOM, Manufacturing Order, Stock Receipt and
            Stock Delivery takes it from the item. Like the item's other key
            fields, it cannot change once the item is in use; items made before
            this box came show "Customer not set" until it is chosen.
          </li>
          <li>
            In the "GST Rates" section, click "Add rate", fill in "From" (the
            date the rate starts) and choose the "GST Rate (%)" from the
            dropdown. The dropdown lists the rates kept centrally by MyERP (0,
            0.25, 3, 5, 18 and so on), so a rate cannot be mistyped; a rate that
            is not in the list cannot be saved. When the law changes, do not
            change the old row: click "Add rate" again and give the new rate
            with its start date. A bill takes the rate in force on the bill
            date, and the item's details mark today's rate "In force". A rate
            you have filled in shows as a plain line, like the units in "Units
            Of Measure": click "Done" after filling a new row, and "Edit" on a
            line to correct it. Once the item is used in any entry, only an
            Owner can change its rates, and only from the day after its last
            entry: a rate that entries have taken is locked (grey, with a
            padlock) and can be neither changed nor removed. A new rate may be
            backdated, as long as no entry of the item falls on or after its
            "From" date.
          </li>
          <li>
            At the top of "GST Rates", tick "Not Eligible for GST Input" for an
            item whose GST cannot be claimed back (blocked credit under CGST
            section 17(5)): staff food and canteen, gifts, club fees, health
            insurance for staff, motor car repairs, works for a building. Keep
            its GST rates: the supplier still charges GST and the bill still
            shows it. But the GST is not booked to "Input CGST", "Input SGST"
            or "Input IGST": it is added to the item's cost. On a bill without
            goods receipt it goes onto the line's expense ledger with the rest
            of the line ("GST not eligible" shows in the Ledger Posting). On a
            bill for goods received it joins the goods' cost like a bill rate
            difference: into stock for what is still in store, into
            consumption for what is already used or sold. Goods billed before
            they come carry it into their value when received; a bill of entry
            adds the import IGST to the goods' cost; a debit note takes it off
            the cost again. Under reverse charge the GST is still paid to the
            government, but none comes back as input credit. GSTR-2B
            Reconciliation leaves it out of "ITC to Claim in 3B". Each bill
            line follows its own item, so one bill can have both kinds. Such an
            item's form shows "GST Input Not Eligible" under its name. Changing the tick changes only bills submitted
            afterwards.
          </li>
          <li>
            "Stock And Planning" has three boxes. In "Batches", tick "Track
            Batches" if you must follow batch numbers, and "Quality Check on
            Receipt" if goods must be checked when they arrive (new batches stay
            in Quarantine until checked). With it ticked, "Check List" picks the
            item's own quality check list; leave it empty to use its item
            group's (see "Quality check lists"). Only an Owner can change these
            two. In "Planning", fill in the "Min Order" (minimum order qty: suggested
            purchases and manufacturing orders are rounded up to it; in the
            item's default unit). "By Branch" works like "Units Of Measure":
            each branch is one line with "Edit" and "Remove" on its right. Click
            "Add branch" for each branch that should be checked (a box opens
            under the lines), pick the "Branch" (only branches that
            keep stock are offered) and its "Fulfilment", which starts as the
            "Main Fulfilment": "Purchase", "Manufacture", "Transfer" or
            "Customer Provided". For "Transfer" pick "Transfer From" (another
            branch of the same company) and give the "Transfer Days" the goods
            take on the way; a transfer branch's shortage is added to what that
            branch needs. Fill in the "Safety Stock" (the least the branch
            should hold) and "Max Stock" (the level a refill brings it back to;
            left empty, a refill goes up to the safety stock, and it cannot be
            below it). Quantities are in the item's default unit. A branch not
            listed is not checked for the item, and "Main Fulfilment" must be
            set once there is a branch line. Click "Done" to put the branch back
            as a line, or "Cancel" to leave it as it was; "Save" at the top
            saves the item. Click "Remove" to take a branch off. (The Excel export keeps the column heading "Order up to" for
            this, so older files still import.)
          </li>
          <li>
            In the "Units Of Measure" section, each unit the item is bought,
            sold or moved in is one line, with "Edit" (and "Remove") on its
            right. The stock unit is added for you. Click "Add unit" for each
            other unit, or "Edit" to change one: a box opens under the lines.
            For a Carton, give "Contains" 4 "Of" "Inner box", and for an Inner box
            "Contains" 6 "Of" "Packet"; the "= Packet" column then shows 24
            by itself. Fill in "Length cm", "Breadth cm" and "Height cm",
            "Net Kg" and "Gross Kg", and the "Barcode". Volume is
            worked out from the size. Under "Used for", tick where each unit is
            the usual one. Click "Done" to put the unit back as a line, or
            "Cancel" to leave it as it was. Nothing is saved on the item until
            you click "Save" at the top. Once the item is in use, the units it
            already has keep their unit and what they contain (they show a
            padlock and have no "Remove"), but you can still add more units and
            change sizes, weights, barcodes and "Used for".
          </li>
          <li>
            The "Setup Check" panel at the top right lists what the automation
            still needs for this item in the company picked at the top right,
            the same marks as Reports › Stock › Item Setup Check, for example
            "No Preferred Supplier" or "No Default BOM". "Fix ›" opens the
            section of the form to fill in. For a missing ledger of the item
            group it opens the item's main group (ledgers are set on the main
            group) at its "Accounts" box; for "Supplier Has No Ledger Here" it
            opens the supplier's ledger in this company, or "Add ledger" with
            the supplier already picked; otherwise a new BOM. From the form
            these open in a new browser tab, so nothing typed is lost; from the
            item's own page they open in the same tab and "Close" comes back. "✓
            All set" means nothing is missing. The item's own page shows the
            same panel and the same sections in the same order.
          </li>
          <li>
            The item's own page and its "Edit item" form also have an
            "Inventory" section just under "General" (closed at first on the
            form; click it to open): the item's stock today in the company
            picked at the top right, the same figures as Reports › Stock ›
            Stock Summary. It has one line for each batch, warehouse and bin
            ("Quantity", "Held", "Free", "Rate ₹", "Value ₹") with a total. A
            batch number opens Batch Trace and a quantity opens the Stock
            Ledger of that batch and bin; under the lines, "Held for" names the
            pick lists and manufacturing orders keeping stock aside. "Open in
            Stock Summary" and "Stock Ledger" open those reports for this item,
            where you can also pick another date. An item that does not keep
            stock shows
            a grey "Not used" bar, and people whose role may not see stock do
            not see the section.
          </li>
          <li>Click "Save".</li>
        </ol>
        <Note>
          A party's item code can belong to only one item, so a code from a
          scanned e-invoice always finds one item. A party appears once on an
          item, and each row needs a name, a code or both. A duplicate starts
          with no customer or supplier names. A missing size is only a reminder
          under the table, not an error, so you can add an item before it has
          been measured. "Whole numbers only" on a unit (for example cartons)
          will stop a quantity such as 2.5 on documents. A barcode can belong to
          one item only.
        </Note>
        <h3>Expense Account</h3>
        <p>
          The "Accounts" section of the item form has one row for each company,
          with its "Expense Account": the ledger a purchase bill without goods
          receipt books this item to (for example "Repairs and Maintenance" for
          a printer's annual maintenance). Only expense ledgers are offered.
          Left empty, the item group's "COGS/Expense Ledger" is used. Save the
          item first; the section then opens. Items kept in stock go to stock as
          before.
        </p>
        <p>
          Use the 8-digit HSN code wherever there is one; it is the code that
          prints on orders, receipts, bills and invoices. Once an item has
          entries its "HSN code" is locked, with one exception: a shorter code
          (such as 090240) can still move to an 8-digit code that starts with
          the same digits (such as 09024020), on the form or by "Export to
          Excel", changing the "HSN" column and "Import from Excel". Entries
          already made keep the code they were made with; new entries use the
          8-digit code. Any other change to the code is refused.
        </p>
        <p>
          Items are never deleted: click "Edit", tick "Disabled" and "Save" to
          stop using one (untick it to bring it back). Use "Duplicate" to start
          a new item from an existing one; barcodes are not copied, and under
          "Supplier Prices" the box "Copy supplier prices" is ticked to copy the
          supplier prices as well (see "Price lists").
        </p>
        <p>
          Once an item is in use (entries such as stock or orders are against
          it), a line at the top of its form says what uses it, and its key
          fields are greyed and cannot be changed: "Goods or
          service", "HSN code", "Delivery HSN code", "Default unit of measure",
          "Maintain stock", "Track batches" and the units of measure. Its "Item
          group" can still be changed, but only to another group under the same
          top-level group. The name, notes and everything else stay open, and
          you can still tick "Disabled". Items made before the brand became
          required are counted under "Needs your attention" on the Dashboard;
          the next time one is saved, pick its brand.
        </p>
        <p>
          To change many at once, use "Actions" at the top of the screen. See
          the chapter "Import, export and print".
        </p>
        <h3>From an entry</h3>
        <p>
          On any saved entry (order, receipt, invoice, return, note, stock
          entry, Manufacturing Order), an item's name in the "Items" box is
          green: click it to open that item's own page, read only. It opens in
          the same tab and "Close" there comes back to the entry; Ctrl+click
          opens it in a new tab. On a form still being filled the item opens in
          a new tab, so the form is kept.
        </p>
      </>
    ),
  },
  {
    id: "boms",
    title: "BOMs (bills of materials)",
    summary:
      "What one batch of an item needs: versions, the one default, where each material comes from, job work and the cost estimate.",
    body: (
      <>
        <p>
          A BOM says what one batch of an item needs: its materials, with a loss
          allowed on each, and the by-products and scrap it gives. Open
          "Masters", then "Items & Stock", then "BOMs" (shown when the company
          has the Production module ticked). BOMs are kept for the whole group,
          like items. The list shows "BOM No", "Item", "Version", "Name",
          "Default", "Makes", "Materials" and "Status"; double-click a row to
          open its page. A BOM posts nothing in the books or the stock.
        </p>
        <h3>Versions and the default</h3>
        <p>
          An item can have several BOM versions, numbered 1, 2, 3 for that item
          (each also gets its own number, BOM-00001). Exactly one active version
          is the item's "Default", marked ★: planning and a new Manufacturing
          Order start from it, and the order can pick another active version
          instead. The first active version of an item becomes the default by
          itself. On a BOM's page, the "Versions" box at the right lists every
          version; "Make default" moves the ★. A "Draft" or disabled version is
          never offered to orders, and the default cannot be disabled until
          another version is made the default.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            Click "New BOM" (or "New BOM" in the "BOMs" box of an item set to
            "Manufacture").
          </li>
          <li>
            Under "What It Makes" pick the "Item", give a "Version Name" (for
            example "New pouch, Nov 2026"; left empty it is "Version 2"), how
            much one batch makes ("Makes Qty" and "Makes Unit", one of the
            item's units), "Valid From", "Status", "Notes" and "Packing" (the
            packing notes: how to pack it, pouch, cartons, sealing). The packing notes are
            copied onto each Manufacturing Order, where they can be changed, and
            print on its batch sheet. "Valid From" fills in by itself with the
            day the BOM is made (a duplicated version gets the day it is
            duplicated); change it only if the version starts on another day.
            "Cleaning" (the cleaning notes) holds this product's own
            checks before production (for example after a flavoured tea), one
            per line: each order lists them after the company's "Pre-Production
            Cleaning" checks.
          </li>
          <li>
            Under "Materials" add each material with its "Qty" (for the quantity
            the BOM makes), "Unit" and "Loss %". The loss is added on top when
            an order works out what to issue: 2.4 kg + 0.5% is 2.412 kg. A
            material cannot be the item itself, cannot be listed twice, and
            cannot be made, through its own default BOM, from the item this BOM
            makes.
          </li>
          <li>
            Under "By-products and Scrap" add what a batch gives besides the
            item, with a "Value per Unit" (0 for scrap with no value). A value
            lowers the cost of the main item.
          </li>
          <li>Click "Save".</li>
        </ol>
        <p>
          "Duplicate as new version" on a BOM's page starts the next version of
          the same item with everything copied: change what is new and save.
          Once a Manufacturing Order uses a version, its materials can no longer
          change; make a new version instead.
        </p>
        <h3>Where materials come from</h3>
        <p>
          "Comes From" shows "Manufactured" for a material with a default BOM of
          its own (its page unfolds it to its own materials; "Show levels" 1, 2
          or All opens them level by level) or one whose "Main Fulfilment" is
          "Manufacture", "Customer's stock" for an item marked "Customer
          Provided", and "Purchased" for the rest.
        </p>
        <h3>Job work</h3>
        <p>
          A BOM is job work when any of its materials is an item marked
          "Customer Provided": it makes goods from a customer's own material,
          and may add some of ours (a carton, say). There is nothing to choose:
          the BOM shows "Job Work For" with the customer named on those items,
          and one BOM cannot use two customers' goods. The customer's items are
          taken from their stock and are only counted, never valued; our own
          materials are costed, and their cost goes to the product. Job work is
          billed under a SAC code and despatched under an HSN code, so the item
          should be a Service that keeps stock, with its SAC code and its
          "Delivery HSN" (Masters › Items); the BOM's page shows both as "Billed
          Under SAC" and "Despatched Under HSN", and warns when the item is not
          set up that way. A customer's goods are never posted to the books,
          only counted.
        </p>
        <h3>Cost (Estimate)</h3>
        <p>
          The page shows a "Rate ₹" and "Cost ₹" for each material and their
          total. A rate is today's FIFO value of the stock held, else the rate
          of the last receipt; a manufactured material is costed from its own
          default BOM. The "Cost (Estimate)" box gives the cost per stock unit
          of the item, next to the other versions' cost. A material never
          received has "no rate" and is named under the box.
        </p>
        <Note>
          "Actions ▾" on the list has "Import from Excel…", "Export All",
          "Export Filtered", "Print" and "Download PDF". The file has the BOMs
          on one sheet and the materials and by-products on sheets of their own,
          each row naming its "BOM" by number. A new BOM in a file needs a
          number of its own (BOM-00050, say) so its materials can name it.
        </Note>
      </>
    ),
  },
  {
    id: "hsn",
    title: "HSN codes",
    summary:
      "The central list of HSN and SAC codes that the item form searches as you type.",
    body: (
      <>
        <p>
          MyERP keeps one list of HSN and SAC codes for everyone, so it is the
          same in every company and is looked after centrally. You cannot change
          it, but you can search it: click "Masters" in the top menu, then "GST
          & Places", then "HSN codes", and type a few digits of the code or
          words from the description. To search one column only, type in the box
          under "HSN code" (the first digits of the code) or under "Description"
          (words from it). Click a code in the list to see its details on the
          right.
        </p>
        <p>
          On the item form, the "HSN" box searches this list as you type. Type a
          few digits, or words such as "turmeric", and click the code you want.
          A code that is not in the list is refused. If a code you need is
          missing, click "Request Addition" (see below).
        </p>
        <h3>Ask for a missing code or GST rate</h3>
        <p>
          Click "Request Addition" at the top of the "HSN codes" screen, or the
          "Not in the list? Request Addition" link under the "HSN code" box on
          the item form (the "GST Rates" section has one too). A new tab opens:
          pick the "List" ("HSN or SAC code", "GST rate", "Country" or "PIN
          code"), type the code or rate, the "Description" for an HSN code, the
          2-letter "Code" for a country, the "City" and "State" for a PIN,
          and a "Note to MyERP" if you like (the green "i" beside a name says
          more), then click "Send
          Request". The same entry cannot be asked for twice while a request for
          it is open, and an entry that is already in the list is refused.
        </p>
        <p>
          Your requests are listed under "My Requests" on that screen with their
          status ("Open", "Added to the list" or "Not needed"). When the team
          decides, a line appears under "Needs your attention" on your
          Dashboard; click "OK" to dismiss it. An added entry is in the list at
          once, for every company.
        </p>
      </>
    ),
  },
  {
    id: "places",
    title: "Countries and PIN codes",
    summary:
      "The central lists of countries, and of PIN codes with their city and state.",
    body: (
      <>
        <p>
          MyERP keeps one list of countries and one of PIN codes for everyone,
          so they are the same in every company. You cannot change them, but you
          can search them: click "Masters" in the top menu, then "GST & Places",
          then "Countries" or "PIN codes", and type in the search box, or in the
          box above a column heading ("PIN Code", "City", "State") to search
          that column only. Click a line to see its details on the right; for a
          PIN code that includes the couriers that deliver there.
        </p>
        <p>
          A customer or supplier's "Country" is picked from the country list (it
          starts at India). The PIN code list gives an Indian address its city
          and state: see the chapter "Ledgers".
        </p>
        <h3>Ask for a missing country or PIN code</h3>
        <p>
          Click "Request Addition" at the top of either screen, or the "PIN not
          in the list? Request Addition" link under the "PIN code" box on an
          address. Pick the "List", fill in the boxes and click "Send Request".
          Once the MyERP team clicks "Approve &amp; Add", the entry is in the
          list for every company, and a line on your Dashboard tells you.
        </p>
      </>
    ),
  },
  {
    id: "central",
    title: "Owner Console",
    summary:
      "For the MyERP software owner: the customers, and the lists kept once for every customer.",
    body: (
      <>
        <p>
          The Owner Console is for the people who run MyERP itself, not for a
          customer. Open it by adding "#/owner" to the MyERP web address, and
          click "Sign in with Google" with the software-owner account. Only the
          Google accounts on the owner list (the "platform-admins" secret kept
          in Google Cloud) get in. That account is not a user inside any
          customer and does not need to be one: the console works even before
          the first customer exists. It shows no customer's entries. A
          customer's Owner cannot open it. "Sign out" at the top right ends the
          owner sign-in.
        </p>
        <p>
          The top menu has "Customers", "Central Lists" and "Requests".
          "Customers" lists every customer group (tenant) with its contact
          person, email and mobile, its status, how much it uses MyERP, its
          "Start Date" and its "Migration Tools" tick: untick it once that
          customer's data is across from its old program, and "Admin",
          "Migration Tools" leaves its menu. Type under "Name", "Short Name" or
          "Contact" to search. Suspended customers are left out unless "Show
          Suspended" under the list is ticked.
        </p>
        <p>
          The boxes at the top add up every customer: "Customers" (active and
          suspended), "People Signed In" this month out of all users, "Entries"
          this month with last month under it, "Database Space" (attachments
          included) and "GST Portal Calls" this month. On each line, "Entries"
          counts submitted entries (orders, receipts, invoices, returns and
          notes, stock entries, manufacturing orders) on the day they were
          submitted; drafts do not count. "Last Sign-in" says when someone last
          signed in and who. "GST Calls" are the calls made to the GST portals
          for e-invoices and e-way bills, failed ones too, since the GSP bills
          them.
        </p>
        <h3>A customer's page</h3>
        <p>
          Click a customer's name. "Usage" shows this month's figures and a bar
          for each of the last 14 days. "Entries by Month" splits the last three
          months by kind of entry. "Companies" lists the customer's companies
          with their GSTIN, modules, branches and entries this month. "Users"
          lists everyone with their roles and last sign-in; only the customer's
          own Owner can add or change them. "GST Portal Calls" splits the calls
          by month and kind. On the right are the "Migration Tools" switch, the
          customer's "Details" (contact, company details, database and
          attachments space) and "Activity", which lists what was done to the
          customer from the Owner Console, by whom and when.
        </p>
        <p>
          "Suspend" stops everyone at that customer from signing in; they see
          "This MyERP account is suspended". Type the "Reason" and click
          "Suspend". Their data stays as it is, and "Reactivate" lets them back
          in. Both go in "Activity", with the reason.
        </p>
        <p>
          While several customers share one web address (before MyERP has its
          own domain, as on the trial site), "Open This Customer" opens that
          customer's MyERP on this address, at its own page (the address
          ends in /g/ and the customer's short name); sign in as one of its
          users. Each tab keeps the customer it was opened on, so two
          customers can be open side by side in two tabs, each with its own
          sign-in. Keep that page as a bookmark to come back to the customer;
          the plain address always opens its usual customer.
        </p>
        <p>
          "KYC Documents" on the customer's page keeps their GST Registration
          Certificate, PAN Card, Certificate of Incorporation, signatory's ID
          and the signed MyERP agreement (and "Other" papers). Pick the
          "Document", then drop its file in the box or click "choose files"
          (PDF, images, Word or Excel, up to 10 MB each). Click the file name to
          open it. Tick "Checked" once you have checked a paper against the
          customer's details; until then it shows "To check". "Remove" takes a
          file off. The files are kept on MyERP's side and only the software
          owner sees them; the customer never does. Adding, checking and
          removing each go in "Activity". The same "KYC Documents" box is on
          "Add Customer": the files you put there are added when you click
          "Save".
        </p>
        <p>
          Some lists are the same for everyone, so MyERP keeps them once in a
          central place instead of in each customer's books: the HSN codes,
          states, countries, PIN codes and which courier delivers to which PIN
          code. "Central Lists" holds them in tabs. "Shared Lists" shows each
          central list with the number of rows in it and the "Load lists from a
          file" box. "GST Units" holds the official GST unit codes (UQC, such as
          KGS or NOS) every customer's units link to: type a "Code" and "Name"
          and click "Save" to add one, "Edit" to correct a name, "Disable" when
          a code is withdrawn (units that already use it keep it). "GST Rates"
          holds the rates every customer's items choose from: type a rate under
          "GST Rate (%)" and click "Add rate", or click "Disable" to stop
          offering a rate for new entries (items that already use it keep it;
          rates are never deleted). "TDS Sections" holds the TDS sections
          purchase bills use, with their rates ("Company / Firm %", "Individual
          / HUF %", "No PAN %") and limits ("One Bill Over ₹", "Year Over ₹")
          from a date ("From"). When the law changes, click "Add section" and
          add a new row for the same section with the new "From" date; bills use
          the row in force on their date. "Edit" corrects a row and "Disable"
          stops it. From 1 April 2026 the Income-tax Act 2025 numbers TDS under
          section 393: each row from that date has its "New Act Section" (for
          example "393(1) Sl. 6(i)" for the old 194C) beside the "Old Section",
          and the "Payment Code" the challan and the TDS return ask for (where
          there are two, the second is for an individual or HUF). "Late Interest
          % a Month" is the interest for deducting TDS late, shown on a TDS
          Adjustment. The rows from 1 April 2025 have only the old number and
          serve bills dated before 1 April 2026. The list covers purchase and
          expense bills: contractors (194C), commission (194H), rent (194I(a),
          194I(b)), buying land or a building (194IA), technical and
          professional fees (194J(a), 194J(b)), director's fees (194J(ba)) and
          purchase of goods (194Q). The rates loaded at the start are the usual
          ones and are to be confirmed by a CA. "Couriers" holds the courier
          list and the requests customers have sent.
        </p>
        <h3>Add a customer</h3>
        <ol>
          <li>In the Owner Console click "Customers", then "Add Customer".</li>
          <li>
            Under "Customer" give the "Name" (for example "Apurva Group of
            Companies"), the "Short Name" (small letters, digits and "-"; it
            becomes the web address later and cannot change) and the "Start
            Date", the day the customer starts on MyERP. Monthly or yearly
            billing will count from that date.
          </li>
          <li>
            Under "Company Details" fill in the "Legal Name", "Constitution",
            "PAN" and "Address" with its "PIN Code". Type the "GSTIN" and click
            elsewhere: the name, address and state fill in from the GST database
            when the lookup is set up, otherwise the state and PAN come from the
            number. The city and state also come from the central PIN list when
            the PIN is in it; otherwise type the "City" and pick the "State".
            "CIN / LLPIN" is only for companies and LLPs. "Billing Email" is
            where MyERP's own invoices will go.
          </li>
          <li>
            Under "Contact" give the customer's "Contact Person", "Email" and
            "Mobile". With "Same person is the Owner below" ticked, that person
            also becomes the customer's Owner; untick it to give a different
            "Name" and "Google Sign-in Email" under "Owner (Super User)".
          </li>
          <li>
            Click "Save". Creating the customer's own database takes about half
            a minute: a "Making the Customer" box at the top shows a green bar
            and the seconds gone, and Save stays greyed out. Keep the page open
            and do not click Save again. The "Customers" list then says the
            customer is ready.
          </li>
        </ol>
        <p>
          The Owner can then sign in with the Google account for that email
          address on the normal sign-in page and set up the companies and the
          other users. Your software-owner account is not added to the customer.
        </p>
        <h3>Load HSN codes or a courier's PIN codes</h3>
        <p>
          The "Load lists from a file" box fills the central lists from a file.
          For HSN and SAC codes, click "Choose file" under "HSN and SAC codes"
          and pick an Excel or CSV file with the code in the first column and
          the description in the second (every sheet of an Excel file is read).
          For a courier's PIN codes, first pick the courier in the box under
          "PIN codes and a courier's coverage", then choose its serviceability
          CSV.
        </p>
        <p>
          A window opens and checks the file first: it says "Checking the file…"
          while it works, and nothing is saved yet. It then shows how many codes
          are new, changed or already there, and lists every row with a problem
          at one time, such as a code that is not 2, 4, 6 or 8 digits or a row
          with no description. Click "Load" (or "Load the rest" when there are
          problems, which leaves those rows out) to save, or "Cancel" to stop. A
          last message says what was loaded. When rows were left out, click
          "Download the left-out rows (Excel)": the file has the same columns
          plus "Why it was left out", so you can correct those rows and load the
          file again. The good rows are already in.
        </p>
        <h3>Add a courier</h3>
        <p>
          The "Couriers" box lists the couriers, aggregators and transporters
          that every customer can pick on a transporter. Customers cannot add to
          it: a courier is added here once MyERP can look it up, such as one
          whose API can be arranged, and then every customer sees it.
        </p>
        <ol>
          <li>
            In the Owner Console click "Central Lists", then the "Couriers" tab.
          </li>
          <li>Click "Add courier" and fill in the "Name" and "Kind".</li>
          <li>
            Fill in "Tracking number looks like" in words, and the "Tracking
            page" with {"{awb}"} where the tracking number goes, so that
            shipments get a "Track" link. "Tracking number pattern" is optional:
            a regular expression that a tracking number must match.
          </li>
          <li>
            Set "Integration" to "Tracking only" or "Booking and tracking" when
            customers can connect their own login with the courier. Under
            "Credentials The Customer Supplies", click "Add credential" for each
            thing a customer must enter, such as "Client ID" or "API Key", and
            tick "Secret" for passwords and keys.
          </li>
          <li>Click "Save".</li>
        </ol>
        <p>
          Couriers are never deleted: click "Edit" and then "Disable" to stop
          offering one; transporters already using it keep it.
        </p>
        <h3>Requests for HSN codes and GST rates</h3>
        <p>
          In the Owner Console click "Requests". Each line is an HSN or SAC code
          or a GST rate a customer asked for, with the customer, who asked, and
          their note. Click "Approve &amp; Add" to put the entry in its list for
          every company; the customer is shown a notice on their Dashboard.
          Click "Not needed" to decline it (they are told that too), or "Reopen"
          to bring a closed request back.
        </p>
        <h3>Courier requests</h3>
        <p>
          When someone saves a transporter with "Not in the list", it appears in
          the "Courier requests" box on Central Lists, "Couriers", with the
          customer, the GSTIN and the note they wrote. If MyERP can look the
          courier up, add it in the "Couriers" box and click "Mark as added";
          click "Not needed" to set a request aside, or "Reopen" to bring it
          back.
        </p>
      </>
    ),
  },
  {
    id: "migration",
    title: "Migration Tools",
    summary:
      "Bringing items, customers and suppliers across from ERPNext, using its own export files.",
    body: (
      <>
        <p>
          "Admin", "Migration Tools" holds the imports from the program you are
          leaving. Each one reads that program's own export file as it is,
          checks every row the way the MyERP form would, and saves nothing until
          every row is right. Only the Owner, and roles with "Import from a
          file", see it. Once your data is across, MyERP support switches
          Migration Tools off for your group and it leaves the menu; it can be
          switched on again at any time.
        </p>
        <h3>Items from ERPNext</h3>
        <ol>
          <li>
            First add the item groups and brands in MyERP. The import only
            matches groups, brands and units; it never makes them. Where a MyERP
            name differs from the ERPNext one, write both in a name map (see
            below).
          </li>
          <li>
            In ERPNext open the Item list, then "Menu" and "Export". Tick
            "Select All", tick the child tables "UOMs" and "Taxes", choose Excel
            and download the file. Do not change it.
          </li>
          <li>
            In MyERP open "Admin", "Migration Tools", and click "Import Items…"
            on the "Items" line. Choose the file under "ERPNext Item Export"
            and, if you have one, the name map under "Name Map". Leave "Leave
            Out Disabled Items" ticked to skip items disabled in ERPNext. Under
            "Delivery HSN For Job-Work Items" give the goods code for items with
            a service code (starting 99) that keep stock, for example 09024040.
            Click "Check file".
          </li>
          <li>
            Problems are listed with the row number of your ERPNext file, for
            example an item group that is not in MyERP or an HSN code that is
            not in the HSN list. Fix them (in MyERP, in the name map or in the
            file) and check again. When every row is right, click "Import".
          </li>
        </ol>
        <p>
          A big file is checked and imported 500 items at a time; the screen
          shows which part it is on. Each part is saved as it goes, so if one
          part stops, the parts before it stay saved. Running the same file
          again is safe: items already imported are found by their code and show
          as "with no change".
        </p>
        <p>
          The name map is an Excel file with two sheets. "Item groups" has the
          ERPNext group in the first column and the MyERP group in a column
          headed "MyERP …"; "Units" does the same for units of measure (for
          example Pcs → Nos, Meter → Metre, Case → Carton). Names not in the map
          are matched as they are, by name or short name. Write "Leave out" (or
          "Not to be imported") as the MyERP group to keep a group's items out
          of the import, as for "Fixed Asset".
        </p>
        <p>
          Each item keeps its ERPNext item code (for example IT-012465) as its
          "Item number". An item already in MyERP with the same code, or the
          same name, gets the code and the file's details instead of a second
          copy. New items made in MyERP afterwards carry on the same series:
          after IT-012465 comes IT-012466. Services count on their own, so
          after the service SER-0153 comes SER-0154.
        </p>
        <p>
          What comes across: item code, item name, item group, brand, default
          unit of measure (matched by name or short name, such as "Kg"), HSN/SAC
          (a code starting with 99 makes the item a "Service", any other a
          "Goods" item), "Maintain Stock", "Allow Purchase", "Allow Sales", "Has
          Batch No" (as "Track Batches") and "Disabled". The "UOMs" table
          becomes the item's units of measure, each holding its conversion
          factor of the default unit. The "Taxes" table becomes the GST rates:
          the rate is read from the template's name ("GST 5% - AO" is 5%), from
          its "Valid From" date, or from 01-07-2017 when it has none. An item
          with no tax template comes in without a GST rate; the check lists them
          so you can add the rate before billing. Description, safety stock,
          lead time, minimum order and every other ERPNext column are left out.
        </p>
        <h3>Customers and suppliers from ERPNext</h3>
        <ol>
          <li>
            First add in MyERP any ledger groups (under Sundry Debtors or Sundry
            Creditors) and credit terms the customers and suppliers need. The
            import only matches them; it never makes them.
          </li>
          <li>
            In ERPNext export four lists, each by "Menu" and "Export", ticking
            "Select All", choosing Excel and leaving the file as it is: the
            Customer list, the Supplier list, the Address list (with the child
            table "Links") and the Contact list (with the child tables "Links",
            "Email IDs" and "Contact Numbers").
          </li>
          <li>
            In MyERP open "Admin", "Migration Tools", and click "Import
            Customers And Suppliers…". Choose each file in its box, and the name
            map if you have one. Under "Make Ledgers In" tick the companies that
            should get the ledgers. Leave "Leave Out Disabled Customers And
            Suppliers" ticked to skip those disabled in ERPNext. Click "Check".
          </li>
          <li>
            The check shows how many parties are new, how many customers and
            suppliers were joined into one party, how many are already in MyERP,
            and the rows to fix, each with its file, row number and ERPNext
            name: a GSTIN that is not valid, a customer and a supplier of the
            same name with different GSTINs, a PIN code that is not in the list, a group or payment terms that
            MyERP does not have. "Download Problems" saves the list. Fix them in
            ERPNext (and export again) or in the files, and click "Check Again".
            When nothing is left to fix, click "Import".
          </li>
        </ol>
        <p>
          A customer and a supplier with the same GSTIN (or, with no GSTIN, the
          same name) become one party with a customer ledger and a supplier
          ledger; in a company the supplier ledger is named with "(Supplier)"
          after it. Two or more customers (or suppliers) with the same GSTIN,
          such as one firm's units with their own names in ERPNext, are joined
          into the first of them: one party, each unit's address named after
          the unit, and the old entries of every unit come to that one ledger.
          A party already in MyERP with the same GSTIN or name is
          matched, not made again: only its empty fields are filled in, and its
          own values stay. Running the import again is safe; it changes nothing
          that is already there.
        </p>
        <p>
          Each address and contact goes to the customers and suppliers its
          "Links" name. An address takes its city and state from its PIN code;
          the first "Preferred Billing Address" is the billing address. A phone
          number that cannot be read is left out (the check says how many). When
          ERPNext's ID is a code, such as CUST-00123, it is kept as the customer
          or vendor number; otherwise MyERP gives the next number. The ERPNext
          name is remembered so that the entries import later finds the party.
          Opening balances stay at zero: the balances come with the entries.
        </p>
        <p>
          The name map is an Excel file with up to three sheets: "Customer
          groups" and "Supplier groups" (the ERPNext group in the first column,
          the MyERP ledger group in a column headed "MyERP …") and "Payment
          terms" (the ERPNext template and the MyERP credit terms). "All
          Customer Groups" goes under Sundry Debtors and "All Supplier Groups"
          under Sundry Creditors without a map. Write "Leave out" as the MyERP
          group to keep a group's customers or suppliers out. Big files are
          checked and imported 100 parties at a time.
        </p>
        <p>
          More tools (the entries since your books began, and their attached
          files) join the list as they are built.
        </p>
      </>
    ),
  },
  {
    id: "report-schedules",
    title: "Report Schedules",
    summary:
      "Mail any report automatically: daily, weekly, monthly, quarterly or yearly, to people, roles, a customer's contacts or any address, as PDF, Excel or both.",
    body: (
      <>
        <h3>Making a schedule</h3>
        <p>
          Open the report and set it up as you want it mailed: the customer,
          branch, view and other filters. Then click "Actions" and "Schedule
          Email…". Reports that can be mailed now: "Customer Item Stock Report",
          "Customer Item Summary", "Stock Summary", "Purchase Register",
          "Accounts Payable" and "Accounts Receivable". More reports will
          follow.
        </p>
        <ul>
          <li>
            <b>Schedule Name.</b> Any name, such as "Chai Bliss weekly stock".
          </li>
          <li>
            <b>Report Settings.</b> The report's filters, taken from the screen
            as it is now. Column searches on the screen are not kept. To change
            the filters, open the report, change them and schedule it again.
          </li>
          <li>
            <b>Period.</b> The dates move with each mail, counted from the day
            it is sent. A report "as on" a day can be "As on the day it is
            sent", "As on the day before", "As on the last day of last month" or
            a fixed date. A report for a period can be "Yesterday", "Last Week
            (Monday to Sunday)", "Month to Date", "Last Month", "Last Quarter",
            "Year to Date (from 1 April)" or fixed From and To dates.
          </li>
          <li>
            <b>How Often.</b> "Daily", "Weekly" (pick the day), "Monthly" (pick
            the date, or "Last day"), "Quarterly" (in January, April, July and
            October) or "Yearly" (pick the month and date), and the time (Indian
            time). Mails go out within the hour.
          </li>
          <li>
            <b>Send To.</b> Pick users, roles (everyone with that role at the
            time it is sent) or, on a customer's report, the customer's own
            contacts (their contacts with an email are filled in for you). You
            can also type any email address and click "Add".
          </li>
          <li>
            <b>Send From.</b> The company whose mail account sends it (set on
            the company screen, under "Mail Account").
          </li>
          <li>
            <b>Attach As.</b> "PDF", "Excel" or "Both": the same PDF as "Print"
            or "Download PDF" and the same Excel as "Export to Excel".
          </li>
          <li>
            <b>Switches.</b> "Skip the mail when the report is empty", and
            "Paused" to stop it for a while.
          </li>
        </ul>
        <p>
          "Send Now to Me" mails the report to you alone at once, to try it.
          Click "Save" to keep the schedule. A report can have as many schedules
          as you like: for example one customer daily and another weekly, each
          with its own schedule.
        </p>
        <h3>Admin › Report Schedules</h3>
        <p>
          Click "Admin" in the top menu, then "Report Schedules". An Owner sees
          every schedule; everyone else sees their own. The list shows each
          schedule's "Report", "Company", "Period", "How Often", "Send To",
          "Next Mail" and "Last Mail" (✓ sent, or ✕ with the reason). Tick "Show
          Paused" to see paused ones too. Click a name to open it: it lists the
          "Mails Sent", and has "Open Report", "Send Now to Me", "Pause" or
          "Resume", "Edit" and "Remove".
        </p>
        <p>
          Each mail is made with the rights of the person who made the schedule,
          checked again every time, so it never shows more than that person can
          see. If a mail cannot be made or sent (the person's role changed, the
          mail account refuses the password, nobody is left in "Send To"), the
          person who made it gets a bell notice saying why.
        </p>
      </>
    ),
  },
  {
    id: "bill-reading",
    title: "Bill Reading",
    summary:
      "For Owners: how supplier bills and challans are read for the Bill Check on purchase invoices and the Challan Check on goods receipts, and what Submit does when they differ.",
    body: (
      <>
        <p>
          Only an Owner sees it: click "Admin" in the top menu, then "Bill
          Reading". The setting is for the whole group, all companies.
        </p>
        <ul>
          <li>
            <b>Free Reading (on This Server).</b> "Read the e-invoice QR code"
            is always on. Tick "Read the page with OCR…" to also read bills
            without a QR code, and the item lines, from scans and photos.
          </li>
          <li>
            <b>Claude AI Reading (Later).</b> Shown for later; not available
            yet. When it is switched on, each bill read costs a few rupees and
            the pages are sent to Anthropic to be read.
          </li>
          <li>
            <b>When the Bill Differs from the Entry on Submit.</b> "Warn, and
            ask for a reason" (the reason is kept in the entry's Activity), or
            "Refuse Submit" (the entry must be corrected; only an Owner may
            still submit it, with a reason). A bill from a different supplier
            GSTIN, or addressed to another company's GSTIN, is always refused.
          </li>
        </ul>
        <p>Click "Save" to keep the change.</p>
      </>
    ),
  },
  {
    id: "group-companies",
    title: "Group Companies and Shared Premises",
    summary:
      "For Owners: the group's other companies as customers and suppliers, and branches of two companies at one address, so stock sold from one company to the other can stay in the same bins.",
    body: (
      <>
        <p>
          Only an Owner sees it: click "Admin" in the top menu, then "Group
          Companies". It is for the company picked at the top right. Set it
          once, before one company of the group sells stock to another while the
          goods stay where they are.
        </p>
        <ul>
          <li>
            <b>Our Other Companies.</b> Each other company of the group, with
            its customer and supplier ledger here, and this company's customer
            and supplier ledger there. They are found by GSTIN (the company's
            own, or a branch's). Click "Make Missing Parties" to add the missing
            ones in both companies, from the company's own name, GSTIN and
            address.
          </li>
          <li>
            <b>Shared Premises.</b> Pick "Our Branch" and "Their Branch at the
            Same Address", then click "Pair Branches". A bin is then the same
            bin in both companies when its area, rack and bin names are the same
            (F01 / A-02 here is F01 / A-02 there), and each branch's default
            store matches the other's. The table shows how many areas, racks and
            bins the branch has, and how many are missing in the other company;
            those are added there when stock is first put in them. "Remove"
            takes a pair away.
          </li>
        </ul>
        <p>
          A branch can be paired with only one branch of each other company. How
          a sale between the companies then works is in "Goods Stay in Place".
        </p>
      </>
    ),
  },
  {
    id: "gst-portal",
    title: "GST Portal Access",
    summary:
      "For Owners: the API logins MyERP uses to make e-invoices and e-way bills on the GST portal, and how many calls it has made.",
    body: (
      <>
        <p>
          Only an Owner sees it: click "Admin" in the top menu, then "GST Portal
          Access". It shows the company chosen at the top right; pick another
          company there to see its logins.
        </p>
        <p>
          First make an API user on the e-invoice portal (einvoice1.gst.gov.in):
          "API Registration", "Create API User", choose "Through GSP" and pick
          Sandbox (Quicko) as the GSP, then choose a user name and password. The
          same user works for e-way bills.
        </p>
        <p>
          Making e-invoices and e-way bills this way is turned on separately on
          the server. Until it is, a note at the top says so, the invoice shows
          no portal buttons and you use the JSON download as before. "Fetch
          details" on a party does not depend on it.
        </p>
        <ul>
          <li>
            <b>Logins by GSTIN.</b> One line for the company's GSTIN and one for
            each branch with its own GSTIN. Click "Add Login" (or "Edit"), type
            the "API User" and "Password" and click "Save". The password is kept
            locked and never shown again; leave it blank when you edit to keep
            it. Fill "e-Way Bill API User" only if you made a separate one on
            the e-way bill portal. Click "Test Connection" to sign in to the
            portal at once; "Last Checked" shows ✓ and the time, or why it
            failed.
          </li>
          <li>
            <b>API Calls.</b> Every call MyERP made to the GST portal, by month
            and by kind ("Portal sign in", "Make e-invoice", "Fetch e-invoice",
            "Fetch e-way bill", the PDFs), with the failed ones, so you can
            check them against the bill from the GSP.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "reset",
    title: "Reset data",
    summary:
      "For Owners: clear a company, or the whole group, back to a clean start.",
    body: (
      <>
        <p>
          This is for staging and trial runs, to start again without setting
          everything up from scratch. It is switched off on live books, and only
          an Owner sees it: click "Admin" in the top menu, then "Reset data".
        </p>
        <h3>The three levels</h3>
        <ul>
          <li>
            <strong>Entries only</strong>: vouchers and stock entries are
            removed. Masters and opening balances stay.
          </li>
          <li>
            <strong>Entries and the masters added to this company</strong>: also
            removes the company's ledgers (with their opening balances), its own
            ledger groups, branches other than the head office, licences and
            certificates, and customers or suppliers no other company uses. The
            standard groups, the head office and the Cash ledger stay.
          </li>
          <li>
            <strong>Whole group back to blank</strong>: every company is cleared
            as above, and the shared items, the credit terms and units you
            added, and the running numbers start again. Companies, users and
            roles stay.
          </li>
        </ul>
        <h3>Clear data</h3>
        <ol>
          <li>
            Choose the "Level" and, for the first two, the "Company". The list
            under "This will remove" shows what will go.
          </li>
          <li>
            Under "Confirm", type the company name exactly (or RESET ALL DATA
            for the whole group).
          </li>
          <li>Click "Reset data" and confirm.</li>
        </ol>
        <Note>
          A backup file of everything removed is saved to your computer the
          moment the reset is done. Keep it: it is the only way to get the data
          back. The reset is also written to the company's "Activity".
        </Note>
        <h3>Trial data</h3>
        <p>
          To try long lists before real data grows that large, the "Trial Data"
          box under the reset makes thousands of made-up records: 6,000
          customers, 4,000 suppliers, 5,000 transporters and 5,000 people. Pick
          the "Company" (it gets their ledgers and transporters) and click "Load
          Trial Data"; it takes a few seconds. Every name starts with "TRIAL",
          customers and suppliers are numbered TCUST- and TVEND- (the real CUST-
          and VEND- numbers are not used up), and nothing is posted. "Remove
          Trial Data" deletes all of them again; if any is already on an entry,
          nothing is removed and the screen says which. Like the reset, this
          works only on staging and trial systems, never on live books.
        </p>
      </>
    ),
  },
  {
    id: "batches",
    title: "Batches",
    summary:
      "The batches (lots) of batch-tracked items, with their mfg and expiry dates and quality status.",
    body: (
      <>
        <p>
          An item keeps batches when "Track batches" is ticked on its form. Each
          batch belongs to one item, and its "Batch No" only has to be different
          from the other batches of that item: two different items may both have
          batch 1234. Batches are shared by every company in the group, like
          items.
        </p>
        <h3>Add a batch</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then
            "Batches".
          </li>
          <li>
            Click "Add batch". The form opens in the same tab. Pick the "Item"
            (only items that track batches are listed) and give the "Batch No".
            If you like, add the "Supplier Batch" (the supplier's own batch
            number), "Mfg Date", "Expiry" and "Notes". Each field's name is on
            the left of its box.
          </li>
          <li>
            Leave "Expiry" blank to have it worked out: the mfg date plus the
            item's "Best before" period.
          </li>
          <li>
            "Status" is "Released" (free to use), "Quarantine" (held for a
            quality check) or "Rejected".
          </li>
          <li>
            Click "Save"; the tab closes and the batch is selected in the list.
          </li>
        </ol>
        <p>
          A goods receipt will also make a new batch from its line as goods are
          received. Pick an item in the box above the list to see only its
          batches. Click a batch to see its details and activity on the right;
          "Edit" (or a double-click) and "Duplicate" open the form. Once a batch
          is used in an entry its item can no longer change. Batches are never
          deleted: tick "Disabled" under "Switches" instead. To change many
          batches at once, use "Actions" (see "Import, export and print").
          "Trace" on a batch's row, or under "Batch Details", opens its Batch
          Trace (see "Batch Trace").
        </p>
      </>
    ),
  },
  {
    id: "batch-trace",
    title: "Batch Trace",
    summary:
      "Where one batch came from, where it is now and where it went: the page for a recall or an audit.",
    body: (
      <>
        <p>
          Batch Trace shows the whole story of one batch, read from the stock
          entries, across every company of the group you may see. It needs the
          right to see stock.
        </p>
        <h3>Open it</h3>
        <ul>
          <li>Scan the QR code on a retention sample label.</li>
          <li>
            Or click "Reports" in the top menu, point at "Stock" and click
            "Batch Traceability" (or "Masters", then "Batches"). The Batches
            list opens: find the batch with the search boxes above the headings
            and click "Trace" on its row (or under "Batch Details" on the
            right).
          </li>
          <li>
            Or click a batch number wherever one shows in green: on a Purchase
            Invoice (under the item), a Goods Receipt's bins, a Purchase Return,
            a Credit Note, a Delivery Note's or Pick List's bins, a Stock
            Transfer, a bin's contents, and the "Batch" column of the Stock
            Summary and Stock Ledger.
          </li>
        </ul>
        <p>
          It opens in the same tab; "Close" goes back, and "Open Batch" shows
          the batch in the Batches list. Ctrl+click opens it in a new tab
          instead; on a form still being filled it always opens in a new tab, so
          the form is kept. Every entry number is a link that opens that entry,
          and a bin opens what is in it now.
        </p>
        <h3>What it shows</h3>
        <ul>
          <li>
            "Batch": the item, batch number, the supplier's batch number, mfg
            date, expiry and quality status. For an item ticked for a
            certification that needs a Transaction Certificate (such as "NPOP
            Organic"), "Transaction Certificate" shows the certificate that
            covers the bought batch, with its date, standard and certification
            body (click it to open it), or "TC pending" in red until one is
            entered (see "Transaction Certificates").
          </li>
          <li>
            "Where It Came From": each entry that brought the batch in, with the
            date, the supplier (with their number and main contact), the
            purchase order, the purchase invoice with the supplier's bill
            number, the branch and the quantity. A customer's own goods (Stock
            Receipt) show the customer. A batch we made shows its Production
            Entry with its Manufacturing Order.
          </li>
          <li>
            "Made From" (a batch we made): every material issued to its
            Manufacturing Order less what came back, with its batch (click it
            for that batch's own trace), the quantity and its "Transaction
            Certificate", or "TC pending" when a certified material has none
            yet; the heading counts those pending. A material we made ourselves
            shows its own materials just under it. An order's issues are not
            split between its days, so every batch of one order shows all of
            the order's materials.
          </li>
          <li>
            "Where It Is Now": each bin or area that holds it, with the branch,
            the bag numbers still there, the quantity, and under "Held For" any
            pick list or Manufacturing Order that has picked it but not taken it
            yet.
          </li>
          <li>
            "Where It Went": delivery notes (with the customer, sales order,
            pick list and sales invoice), own use, purchase returns to the
            supplier and stock deliveries of a customer's own goods under "Out";
            sales returns (credit notes) under "Back". A stock transfer between
            our branches says "Moved …, still ours" and counts as neither.
          </li>
          <li>
            "Every Move" (folded): each stock entry line with its bin and the
            running balance, cancelled entries too.
          </li>
          <li>
            On the right, "Balance" (received, sent out, came back, moved
            between branches, in stock now and held) and "Customers Who Got It":
            the recall list, each customer with their number, main contact and
            the quantity they got less what came back.
          </li>
        </ul>
        <p>
          A cancelled entry is left out of the three lists, as it moved nothing.
          A batch issued to production shows the Material Issue under "Where
          It Went".
        </p>
        <h3>Print or keep a copy</h3>
        <p>
          "Actions ▾" at the top right has "Print" and "Download PDF": the whole
          trace on A4 with the batch, the balance, each list and the customers,
          with the column headings on every page and "Page n of m".
        </p>
      </>
    ),
  },
  {
    id: "connections",
    title: "Connections",
    summary:
      "At the bottom of every entry, and on customers, suppliers and items: the linked entries, with counts and links.",
    body: (
      <>
        <p>
          Every entry screen (Purchase Order, Goods Receipt, Purchase Invoice,
          Purchase Return, Debit Note, TDS Adjustment, Sales Order, Pick List,
          Delivery Note, Sales Invoice, Credit Note, Manufacturing Order and
          Stock Transfer) has a "Connections" box at the bottom of the page,
          once the entry is saved. Click its title bar to fold it; folded, the
          bar still reads the counts, such as "PO 1 · GRN 2 · Return 1 · Debit
          Note 1".
        </p>
        <h3>What it shows</h3>
        <ul>
          <li>
            A strip across the top with the chain the entry sits in, such as
            "Purchase Order → Goods Receipt → This Purchase Invoice → Purchase
            Return → Debit Note", so you can see where you are.
          </li>
          <li>
            The linked entries in groups, such as "Came From", "Returns and
            Notes" and "Paid and Adjusted" on a purchase invoice, or "Made For
            It", "Sent" and "Returns and Receipts" on a sales order. Entries two
            or three steps away are shown too: a purchase order shows the
            invoices and debit notes of its goods receipts, and a sales order
            the invoices and credit notes of its delivery notes.
          </li>
          <li>
            Each kind of entry has its count, then each entry's number, date,
            amount and status ("Draft" grey, "Cancelled" red). A kind with
            nothing yet shows greyed with a dashed border.
          </li>
          <li>
            A purchase or sales invoice also has "Expenses Against It": the
            expense bills (freight, loading and the like) that name it in their
            "Expense Against" box, each with the amount put against this bill
            ("of" the whole expense bill when it was split), and at the top the
            total and its share of this bill's value before GST. A bill without
            goods receipt shows "Expense Against": the bills it was spent for.
          </li>
          <li>
            Payments and receipts, and the Material Issue and Production Entry
            of a Manufacturing Order, are not built yet; their place shows in a
            dashed yellow box.
          </li>
        </ul>
        <h3>Open or make an entry</h3>
        <p>
          Click a number to open that entry in the same tab; its "Close" comes
          back here (Ctrl+click opens it in a new tab). The "+" beside a kind
          makes a new one from this entry, the same as the matching line in
          "Create ▾" at the top: for example a "Debit Note" or "Supplementary
          Bill" from a submitted purchase invoice, or a "Credit Note" from a
          submitted sales invoice. It shows only when "Create ▾" would offer it
          and your role may make it.
        </p>
        <h3>Open Saved Draft</h3>
        <p>
          If the next document has already been saved as a draft (an invoice for
          this receipt, a debit note for this return, a delivery note for this
          order), MyERP opens that draft instead of starting a second one. The
          line in "Create ▾" then reads "Open Saved Draft:" and the kind, for
          example "Open Saved Draft: Purchase Invoice". The "+" in Connections
          and the button at the right of a list (where it would say "Make
          Purchase Invoice", "Make Debit Note" or "Make Invoice") say "Open
          Saved Draft" and do the same. A pick list that is still being picked
          counts as a draft too. Finish the draft and click "Submit"; after that
          the usual button comes back if more is left to do.
        </p>
        <p>
          Kinds your role may not see are left out: a "Storekeeper", for
          example, does not see TDS Adjustments. Only entries of the company you
          are working in are shown.
        </p>
        <h3>On a customer or supplier</h3>
        <p>
          In "Masters" › "Accounts" › "Ledgers", click a customer's or
          supplier's ledger: the panels on the right end with "Connections",
          listing only the kinds it has in this company (Sales Order, Delivery
          Note, Sales Invoice, Credit Note, Purchase Order, Goods Receipt,
          Purchase Invoice, Purchase Return, Debit Note, Stock Receipt, Stock
          Delivery, Manufacturing Order, TDS Adjustment) with the count. "All n
          →" opens that list showing "All" (drafts and cancelled too) with its
          column search already filled with the party's name; clear it with
          "Clear searches".
        </p>
        <h3>On an item</h3>
        <p>
          Open an item from "Masters" › "Items & Stock" › "Items" ("View"):
          "Connections" near the bottom shows, for the company picked at the top
          right, how many sales orders, delivery notes, sales invoices, credit
          notes, purchase orders, goods receipts, purchase invoices and purchase
          returns name the item, the BOMs that make it and those that use it as
          a material, its Manufacturing Orders and its batches. The latest five
          of each are listed, newest first; click a number to open it. A batch
          opens its "Batch Trace".
        </p>
      </>
    ),
  },
  {
    id: "quality-check-lists",
    title: "Quality check lists",
    summary:
      "The checks made on goods received: which list applies to an item, a supplier's extra checks, and each company's Receipt Checks.",
    body: (
      <>
        <p>
          A quality check list is a named list of the checks made on goods
          received, such as "Raw Tea Receiving" (moisture, foreign matter,
          grade, liquor and aroma, certificate of analysis) or "Carton
          Receiving" (print, shade, board GSM, size). The lists are shared by
          every company in the group. Only an Owner adds or changes a list, or
          says where one is used; everyone else can look.
        </p>
        <h3>Add a list</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then "Quality
            check lists".
          </li>
          <li>
            Click "Add Check List". Give the "Name" and choose "Packages" (the
            packages to open): "√n + 1" (25 bags received means 6 opened), "All
            packages", "A fixed number" (fill in "How Many") or "A share of the
            packages (%)" (fill in "Share %"). "Checked By" names the role that
            may submit the inspection; leave it as "Anyone with Quality rights"
            otherwise.
          </li>
          <li>
            In "Checks", fill one line per check: the "Check" name (and, under
            it, how to check it), and "How Checked": "Pass / Fail"; "Reading"
            with a Min, a Max or both and its "Unit" (Moisture, Max 7, %);
            "Choice" with its answers separated by commas, the first one being
            the one that passes ("As ordered, One grade off, Wrong grade"); or
            "Document", which needs a file attached (the supplier's certificate
            of analysis).
          </li>
          <li>
            Tick "Each Package" for a check made on every package opened (one
            reading per bag), "Must Pass" for a check whose failure only an
            Owner may overlook, with a reason, and "Photo" when a photo must be
            taken. The arrows change the order; "Add Check" adds a line.
          </li>
          <li>Click "Save".</li>
        </ol>
        <h3>Where a list is used</h3>
        <p>
          Only the item's settings decide whether goods are checked; nobody
          chooses on the receipt.
        </p>
        <ul>
          <li>
            Item: tick "Quality Check on Receipt" in the "Batches" box of "Stock
            And Planning". Its "Check List" is the item's own; left empty, the
            item group's list is used.
          </li>
          <li>
            Item group: "Receiving Check List" in its "Quality" box, for its
            items without a list of their own. A sub-group without one uses the
            group above it.
          </li>
          <li>
            Supplier: on the supplier's ledger, the "Quality" box in the "GST
            And Credit" section has "Extra Checks": a list added to every
            checked item from that supplier (a new supplier on trial, or one
            with past complaints), with an optional "Until" date after which
            they stop.
          </li>
          <li>
            Every receipt: click "Admin", then "Quality Settings", and pick each
            company's "Receipt Checks", the checks the store keeper answers
            while unloading (vehicle clean and dry, seal intact, no pests or
            smell, cartons dry and not crushed).
          </li>
        </ul>
        <p>
          A list in use is never deleted: tick "Disabled" to stop offering it;
          items and suppliers that have it keep it. The "Items" and "Item
          Groups" columns show where each list is picked. To change many lists
          at once, use "Actions" at the top of the screen (the checks get a
          sheet of their own).
        </p>
      </>
    ),
  },
  {
    id: "quality-inspections",
    title: "Quality inspection",
    summary:
      "Checking a batch held in Quarantine after a goods receipt, then passing or rejecting it.",
    body: (
      <>
        <p>
          A submitted goods receipt makes one waiting inspection for every new
          batch of an item ticked "Quality Check on Receipt" (see "Quality check
          lists" for which list is used). Until the inspection is submitted the
          batch is "Quarantine": it is in stock but never picked, issued or
          sold. No stock or ledger entry is made by an inspection.
        </p>
        <h3>Inspect a batch</h3>
        <ol>
          <li>
            Click "Entry" in the top menu, then "Quality", then "Quality
            Inspection". The "Waiting" view lists the batches still to check,
            oldest first; double-click one (or click its bell notice, or the
            link in the goods receipt's "Quality Inspections" box).
          </li>
          <li>
            "What Came In" shows the "Receipt" (the goods receipt), supplier, item, batch and
            quantity, the "Check List" used (the item's, or its item group's,
            plus the supplier's "Extra Checks") and who checks it. Set the
            "QC Date" (the inspection date) if it is not today.
          </li>
          <li>
            "Packages To Open" marks the bags to open and sample, spread over
            the batch (√n + 1 unless the list says otherwise). Click a bag to
            add or take it off.
          </li>
          <li>
            In "Checks", answer each check. A check marked "Each Package" gets
            one answer per bag opened. The "Result" column shows "Pass", "Fail"
            or "Not Done" as you type. Add the certificate of analysis, lab
            report or photos in "Attachments" (files on the goods receipt count
            too).
          </li>
          <li>
            In "Result" pick "Pass Whole Batch", "Pass, Reject Some Bags" or
            "Reject Whole Batch", add "Remarks" if needed, and click "Submit"
            ("Save" keeps it as a draft). With "Pass, Reject Some Bags", the
            "Bags Rejected" list starts with the bags that failed a check made
            on each package; click a bag to add or take it off. The line under
            it shows what is released and what is held.
          </li>
        </ol>
        <ul>
          <li>Pass makes the batch "Released": it can be picked and issued.</li>
          <li>
            "Pass, Reject Some Bags" releases the batch but holds the bags
            ticked: they show "Rejected by quality" in red on the goods receipt
            and the bin's contents, and no pick list, scan, issue or transfer
            takes them.
          </li>
          <li>
            "Reject Whole Batch" makes the batch "Rejected": it is held for
            good.
          </li>
          <li>
            With bags or the whole batch rejected, the Purchase role and Owners
            get a bell notice, and Submit makes a draft Purchase Return of the
            rejected goods (reason "Quality rejected"), shown in the "Sent Back"
            box and under "Create ▾". Purchase checks it, adds the transport
            details and submits it.
          </li>
          <li>
            A failed "Must Pass" check stops the goods being released: with
            "Pass, Reject Some Bags" every bag that failed it must be ticked.
            Only an Owner may otherwise tick "Release Anyway" (on the "Override" row) and give the
            reason; it is shown on the inspection for good.
          </li>
          <li>
            "Print ▾" has the "Inspection Report" (what came in, the bags
            opened, every check with its answer, the result and signatures) to
            send with the return or keep for audits, and "Download PDF".
          </li>
          <li>
            If the check list names a role in "Checked By", only that
            role (or an Owner) can submit.
          </li>
          <li>
            Only an Owner can cancel an inspection ("Cancel", with the reason):
            the batch goes back to "Quarantine", held bags are freed, its draft
            Purchase Return is set aside, and the receipt can then be cancelled
            too. A submitted Purchase Return must be cancelled first.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "brands",
    title: "Brands",
    summary:
      "The brand names that items are sold under, picked on the item form.",
    body: (
      <>
        <p>
          Brands are one list shared by every company in the group. An item
          picks its brand in the "Brand" box on the General tab of the item form
          (click the box and type a few letters to narrow the list).
        </p>
        <h3>Add a brand</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then
            "Brands".
          </li>
          <li>
            Click "Add brand". The form opens in the same tab. Give the "Name"
            (for example Apurvam) and, if you like, "Notes" (on the same line,
            each name on the left of its box).
          </li>
          <li>
            Click "Save"; the tab closes and the brand is selected in the list.
          </li>
        </ol>
        <p>
          Click a brand in the list to see its details on the right, with its
          activity below. "Edit" (or a double-click on the row) and "Duplicate"
          open the form. Brand names must be different, whatever the capital
          letters. The "Items" column shows how many items carry each brand.
          Brands are never deleted: on the form, tick "Disabled" under
          "Switches" to stop offering a brand, and untick it to bring it back;
          items already using it keep it. To change many brands at once, use
          "Actions" at the top of the screen (see "Import, export and print").
        </p>
      </>
    ),
  },
  {
    id: "origins-certifications",
    title: "Origins and Certifications",
    summary:
      "Where an item's goods come from (Darjeeling, Assam) and the certifications it carries (NPOP Organic, Fairtrade), to sort items and reports.",
    body: (
      <>
        <p>
          Two short lists, each shared by every company in the group. An item
          picks one origin in the "Origin" box of its General section, and
          ticks the certifications it carries in its "Certifications" section.
          The Items list can then show and search both (see "Items").
        </p>
        <p>
          The certifications list starts with "NPOP Organic", "EU Organic",
          "NOP Organic", "Fairtrade" and "Rainforest Alliance". The origins
          list starts with "Not Applicable", which every item gets until an
          origin such as Assam or Darjeeling is picked; add the tea origins
          you need.
        </p>
        <h3>Add an origin or a certification</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then
            "Origins" or "Certifications".
          </li>
          <li>
            Click "Add origin" (or "Add certification"). Give the "Name" (for
            example Darjeeling) and, if you like, "Notes" beside it, then click "Save".
          </li>
        </ol>
        <p>
          You can also add an origin straight from the item form: type the new
          name in the "Origin" box and pick 'Create "…"'. A certification added
          to the list shows at once as a new tick box on every item form.
        </p>
        <p>
          Names must be different, whatever the capital letters. The "Items"
          column shows how many items carry each one. Neither is ever deleted:
          tick "Disabled" on the form to stop offering it. Items that already
          have it keep it; it is no longer offered for new picks. To change
          many at once, use "Actions" at the top of the screen (see "Import,
          export and print").
        </p>
        <p>
          A certification has the tick "Needs Transaction Certificate" when
          goods bought under it come with a Transaction Certificate from the
          seller's certification body (organic NPOP, EU and NOP start ticked).
          Bills of items carrying it then wait for their certificate (see
          "Transaction Certificates"). The bodies that issue certificates are
          kept in "Certification Bodies", next to "Certifications", and work
          the same way.
        </p>
      </>
    ),
  },
  {
    id: "contacts",
    title: "Contacts",
    summary:
      "One record per contact person, shared by every customer and supplier they deal for; find and merge contacts kept twice.",
    body: (
      <>
        <p>
          A contact person is kept once, even when they deal for several
          customers or suppliers (one person handling three group firms, say).
          Their "Name", "Phone" and "Email" belong to the person: change them
          once and every party shows the new details, on its screen, its mails
          and its prints. What they are on each party ("Designation" and the
          contact types "Main", "Accounting", "Shipping", "Purchase", "Sales")
          is set on that party's own "Contacts" box.
        </p>
        <h3>The Contacts list</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Accounts", then "Contacts".
          </li>
          <li>
            The list shows each person's "Name", "Phone" (with the other phone
            after it), "Email" and the parties they are "Contact For". Type in
            the boxes above the headings to search; under "Contact For", type
            part of a party's name.
          </li>
          <li>
            Click a row to see its details at the right; "Open" (or a double
            click) opens the person.
          </li>
        </ol>
        <h3>Change a contact</h3>
        <p>
          On the person's page ("Name" and "Phone" on the first line, "Email"
          and "Other Phone" on the next, "Notes" below), change what you need
          and click "Save". The box "Contact For These Parties" lists
          every party with its designation and contact type there; click a
          party's name to open it. A phone belongs to one person only: a number
          another contact already has is refused, with an "Open" link to that
          contact. "Other Phone" is for an office line and may be shared; an
          email may be shared too (an accounts@ mailbox). Tick "Disabled" to
          stop offering the person under "Add Contact"; the parties keep them.
          "Add Contact" here makes a person on their own, to add to parties
          later.
        </p>
        <h3>Possible duplicates and merging</h3>
        <p>
          Tick "Show Possible Duplicates" to list contacts that may be one
          person kept twice: the same name (capitals and spaces aside), or the
          same email on two contacts. Click one, then "Merge…" at the right. In
          "Merge With", pick the other one (the look-alikes on the list are
          offered first; you can also type any name, phone or email). Pick which
          "Name", "Phone" and "Email" to keep and click "Merge". The two become
          one contact linked to the parties of both; the phone not kept goes
          into "Other Phone". Each party keeps its designation and contact
          types; a party that had both becomes one line with the types of both,
          and orders that mailed either go on mailing the one left. When MyERP
          was updated, contacts with the same phone, or the same email and name,
          were merged automatically.
        </p>
      </>
    ),
  },
  {
    id: "sales-people",
    title: "People (salesmen, purchasers, stores)",
    summary:
      "The people who sell to customers, buy from suppliers or receive goods in the stores, picked on customers, suppliers and goods receipts.",
    body: (
      <>
        <p>
          People is one list shared by every company in the group. A person here
          does not need to sign in to MyERP. A customer picks its "Salesman" and
          a supplier its "Purchaser" from this list, and each company can pick
          someone different for the same party. A goods receipt picks "Received
          By" and "Checked By" from the people ticked "Stores".
        </p>
        <h3>Add a person</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "People & Transport", then
            "People".
          </li>
          <li>
            Click "Add person". The form opens in the same tab. Give the "Name",
            and if you like the "Mobile", "Email" and "Notes".
          </li>
          <li>
            On the "Works As" row, tick "Salesman", "Purchaser", "Stores", or
            more than one (the green "i" beside it says what each does). A Salesman is offered on customers, a Purchaser on
            suppliers, Stores on goods receipts.
          </li>
          <li>
            For a Stores person, pick the stores they look after under "Stores
            Looked After" ("Add Store"; "Remove" takes one off). Their Warehouse
            home page shows the work of these stores.
          </li>
          <li>
            For a Salesman, "Commission and Target" holds the commission % and
            the monthly sales target ₹ ("Add Line" with "From Date", "Commission
            %" and "Monthly Target ₹"). Each line applies from its date until the
            next one, so a change keeps the old figures for earlier months. They
            are read by Reports › Sales › Salesman-wise Sales and Commission;
            nothing is posted.
          </li>
          <li>
            If the person also signs in to MyERP, pick them in "MyERP User".
            Otherwise leave it at "None (no sign-in)".
          </li>
          <li>
            Click "Save"; the tab closes and the person is selected in the list.
          </li>
        </ol>
        <p>
          You can also add someone straight from a customer, supplier or goods
          receipt: type the name in "Salesman", "Purchaser" or "Received By" and
          pick 'Create "…"'. Those boxes, and the people boxes on purchase and
          sales orders, stock entries and manufacturing orders, look the person
          up as you type: they show the first 50 names, so type part of a name
          or mobile number to find anyone else.
        </p>
        <p>
          The list shows 25 people a page; "Showing 1–25 of …" and the page
          buttons under it move through the rest. Type in the boxes above the
          headings to search a column (in "Works As", "sales", "purch" or
          "store"), click a heading to sort by it (click again for Z to A), and
          pick the columns you want with "Actions" › "Choose Columns…" ("Email"
          and "Notes" can be added). Disabled people are hidden until you tick
          "Show Inactive People", which shows them in A to Z order with the others.
        </p>
        <p>
          Click a person in the list to see their details on the right, with
          their activity below. The "Parties" column counts the customers and
          suppliers that have picked them. Names must be different, whatever the
          capital letters. Someone picked as a customer's salesman keeps the
          "Salesman" tick, a supplier's purchaser keeps the "Purchaser" tick,
          and someone named on a goods receipt keeps the "Stores" tick. People
          are never deleted: tick "Disabled" to stop offering them; parties that
          already have them keep them. To change many at once, use "Actions" at
          the top of the screen (see "Import, export and print").
        </p>
      </>
    ),
  },
  {
    id: "item-groups",
    title: "Item groups",
    summary:
      "The tree of groups and sub-groups that items sit in, such as Raw material > Spices.",
    body: (
      <>
        <p>
          Item groups are one tree shared by every company in the group, built
          the same way as ledger groups. Each item sits in one group, which you
          pick in the "Item group" box on the item form (it must be filled in;
          click the box and type a few letters). Only a group with no sub-groups
          is offered there, so an item always sits in the lowest group, such as
          "Whole spices" and not "Spices". A group that already has items cannot
          be given a sub-group until its items are moved to another group.
        </p>
        <h3>Add a group</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then "Item
            groups".
          </li>
          <li>
            Click "Add group" for a main group, or click "+ Sub-group" beside a
            group to add one under it. The form opens in the same tab. Give the
            "Name" (for example Whole spices) and, if you like, "Notes". Each
            field's name is on the left of its box; a green "i" after a name
            shows its help.
          </li>
          <li>
            To place a group elsewhere, change the "Under" box. A group cannot
            go under itself or a group below it.
          </li>
          <li>
            An Owner may pick the receiving "Check List" in the "Quality" box: its
            items ticked "Quality Check on Receipt" that have no list of their
            own are checked with it. A sub-group with none uses the group above
            it.
          </li>
          <li>
            Click "Save"; the tab closes and the group is selected in the list.
          </li>
        </ol>
        <p>
          The arrow beside a group folds or opens the groups under it, and "Show
          levels" opens the tree to the depth you pick. The "Items" column
          counts the items in a group and in the groups below it; click the
          number to see those items in the Items list (the line under the
          "Items" title names the group; click "Show all items" to see every
          item). Click a group to see its details on the right, with its
          activity below. "Edit", "Duplicate" and "+ Sub-group" each open the
          form.
        </p>
        <p>
          To find a group, type in the "Search" box above "Group" (or above
          "Notes"). Only the groups that hold every word you typed are shown,
          with the groups above them in grey so you can see where each one sits.
          The line above the list says how many match, for example "6 of 261
          groups match". Clear the box to see the whole tree again.
        </p>
        <p>
          Once an item sits in a group, or in a group below it, that group can
          be moved only under another group of the same main group, so reports
          keep their meaning; the form shows a line "In use: ..." at the top and
          offers only those groups in "Under". Names and notes can still be
          changed. Names must be different whatever the capital letters. Groups
          are never deleted: on the form, tick "Disabled" under "Switches" to
          stop offering a group, and untick it to bring it back; items already
          in it keep it. To change many groups at once, use "Actions" (see
          "Import, export and print"); in an import file, list a group before
          the groups under it.
        </p>
        <h3>Accounts of a main group</h3>
        <p>
          The accounts that the items of a group post to are set once, on the
          main group, and every group and item under it uses them. Open a main
          group and fill the "Accounts" box: there is one row for each company,
          with four ledgers to pick (click the box and type a few letters).
          "Stock Ledger" holds the value of the stock on hand and lists the
          ledgers under Stock-in-Hand. "COGS/Expense Ledger" takes the cost of
          stock goods when they are sold, of stock used inside the company or
          written off, and of items that keep no stock, such as stationery or a
          service; it lists expense ledgers. "Sales Ledger" takes the group's
          sales on sales invoices (and of a service group, charges such as
          freight); it lists income ledgers, such as one under Sales Accounts.
          "Services Sales Ledger" takes the group's items whose Item Type is
          "Service", job work included, on sales invoices and credit notes,
          so goods and services of one group can go to separate sales
          ledgers. Leave it empty and services go to the "Sales Ledger" as
          before.
          Leave a company empty if it does not use the group. A group under a
          main group shows the same accounts read only, with a link to open the
          main group. The "Accounts" panel on the right of the list shows them
          too. An entry (such as a Goods Receipt) cannot be submitted while its
          items' main group lacks these ledgers; its "Set ledgers" button opens
          the group here, at the "Accounts" box.
        </p>
        <p>
          Once any stock entry or purchase is posted against a company's
          accounts, that company's row is greyed and the
          reason; the other companies' rows stay open. A "Sales Ledger" or
          "Services Sales Ledger" still empty can be picked on a locked row;
          once picked, it locks too.
        </p>
      </>
    ),
  },
  {
    id: "units",
    title: "Units",
    summary:
      "The list of units of measure (Packet, Carton, Kilogram) that items will use.",
    body: (
      <>
        <p>
          Units are one list shared by every company in the group. Items will
          pick their units from it. The list starts with the usual ones (Nos,
          Packet, Inner box, Carton, Pallet, Bag, Bottle, Kilogram, Gram, Tonne,
          Litre, Millilitre, Metre) and one unit for every other GST unit code,
          from Bale and Box to Square Foot, Unit and Yard, so every unit GST
          returns know is there already.
        </p>
        <h3>Add a unit</h3>
        <ol>
          <li>
            Click "Masters" in the top menu, then "Items & Stock", then "Units".
          </li>
          <li>
            Click "Add unit". The form opens in the same tab. Give the "Name"
            (for example Drum) and a "Short Name" (for example drm).
          </li>
          <li>
            Pick the "GST Code", the GST unit code (click the box and type a few letters to
            narrow the list). This is the official code GST returns use for the
            unit (for example CTN for carton, KGS for kilogram). If none fits,
            pick OTH (Others), as the starting "Pallet" does.
          </li>
          <li>
            On the "Options" line, tick "Whole numbers only" for units that cannot be split, such as
            cartons: a quantity like 2.5 cartons will then be refused on
            documents.
          </li>
          <li>
            Click "Save"; the tab closes and the unit is selected in the list.
          </li>
        </ol>
        <p>
          Click a unit in the list to see its details on the right, with its
          activity below. "Edit" (or a double-click on the row) and "Duplicate"
          open the form.
        </p>
        <p>
          Once an item uses a unit, its "GST Code" and "Whole numbers only"
          cannot be changed, so old records keep their meaning: the form shows a
          line "In use: ..." at the top and greys those two fields. The name can still be corrected.
        </p>
        <p>
          Wherever a unit is picked or shown in the masters, such as on an item,
          it reads with its short name in brackets, for example "Kilogram (Kg)".
          Entry screens and reports will show the short name alone ("Kg"). Names
          and short names must be different from each other, whatever the
          capital letters. Units are never deleted: on the form, tick "Disabled"
          under "Switches" to stop offering a unit, and untick it to bring it
          back. Items that already use it keep it.
        </p>
        <p>
          To change many units at once, use "Actions" at the top of the screen.
          See the chapter "Import, export and print".
        </p>
      </>
    ),
  },
  {
    id: "import-export",
    title: "Import, export and print",
    summary:
      "Download a master list to Excel, fill or correct it, bring it back in, or print it.",
    body: (
      <>
        <p>
          Every list screen has an "Actions" button at the top right. Click it
          for a short list: "Print", "Download PDF" and "Choose Columns…" on
          every list (see "Choosing the columns of a list" under "Getting
          started"), and on masters also "Import from Excel…" and "Export to
          Excel". They work the same way everywhere. Import and export are on
          "Units", "Credit terms", "Items", "Item groups", "Brands", "Ledgers",
          "Ledger groups", "Branches", "Licences and certificates" and
          "Transporters". "Companies" has "Print" and "Download PDF" only: add a
          company with "Add company". The columns are always the fields of that
          master's form, so when a field is added to the form it appears in the
          file too.
        </p>
        <h3>Export to Excel</h3>
        <p>
          Click "Actions" and then "Export All" to download the whole list as an
          Excel file (.xlsx). The first column, "ID", is MyERP's own number for
          each record. The second sheet, "How to fill", lists every column,
          whether it must be filled, and what may be written in it (for example
          the GST unit codes, or Yes and No).
        </p>
        <p>
          To export only part of a list, type in the column search boxes first
          (on "Ledgers" you may also pick a group), then click "Actions" and
          "Export Filtered" (under "Excel"). The line shows how many records it
          will export. It takes every record the searches find, on all pages,
          not just the page you see, and inactive ones only when "Show Inactive"
          is ticked. The file is the same as "Export All", with the rows inside
          those records on their own sheets, so it can be imported as it is. The
          line is greyed out until something is typed in a search box. To copy
          masters into another MyERP (for example from a trial copy into the
          live one), clear the "ID" column before importing there: item,
          customer and vendor numbers are kept.
        </p>
        <h3>Rows inside a record</h3>
        <p>
          Some masters keep a small table inside each record: the parts of a
          credit term, or an item's "Units of measure" and "GST rates". These
          come out on sheets of their own, named as on the form ("Parts", "Units
          of measure", "GST rates"). Each row's first column says which record
          it belongs to, by name (for example the item's name), or by its ID.
          Other masters are written by name too: write "Carton" or "ctn" for a
          unit, and "On delivery" for when a part is due.
        </p>
        <p>
          On import, a record listed on the first sheet gets exactly the rows
          listed for it on these sheets, so add, change or delete rows there as
          you would on the form. To leave them as they are, delete the whole
          sheet from the file. CSV files hold only the first sheet, so they
          never change these rows.
        </p>
        <h3>Ledgers</h3>
        <p>
          Ledgers belong to one company, so "Actions" on the Ledgers screen work
          on the company you are working in (picked at the top right). "Under
          group" is the group's name in that company. Customers and suppliers
          are ledgers too: their details ("GST type", "GSTIN", "State", "Credit
          terms", "Salesman or purchaser" and so on) are columns on the same
          sheet, left empty for other ledgers such as cash or expenses. Their
          "Opening bills", "Addresses", "Contacts" and "Bank accounts" have
          sheets of their own, each row starting with the ledger's name. On the
          "Bank accounts" sheet, "Bank (from IFSC)" and "Branch (from IFSC)" are
          filled from the IFSC and anything typed in them is ignored; an IFSC no
          bank branch has is refused. An empty "Account holder name" takes the
          supplier's name. Opening balances must add up with their bills, as on
          the form.
        </p>
        <p>
          A customer or supplier that another company of the group already has
          cannot be added by import: open "Add ledger" and pick it under
          "Existing customer or supplier", so both companies share one record.
        </p>
        <h3>Print and Download PDF</h3>
        <p>
          "Print" prints the list as a plain columnar report: the screen's
          title, the company (or group) and today's date at the top, then the
          list with its column headings. Your browser's print window opens; pick
          a printer. "Download PDF" saves the same report as a PDF file, ready
          to email: landscape A4, column headings repeated on every page,
          amounts on the right in Indian style (1,23,456.00), and "Page 1 of 3"
          at the foot of each page. When a company has "Printing" ticked on its
          setup, the first page carries the small Lord Ganesha image at the top
          centre.
        </p>
        <p>
          On a master the report leaves out the ID and any column that is empty
          in every row; on Ledgers it shows the main columns only (name, group,
          opening balance, currency, customer and supplier numbers, GST details,
          credit terms, active). On "Ledger groups" and on other lists (Users,
          Roles, Companies, HSN codes) the report is the table on the screen:
          what you have searched for, picked or unfolded is what prints. Buttons
          such as "Edit" and "Duplicate" are left out.
        </p>
        <h3>Import</h3>
        <ol>
          <li>
            Click "Actions", then "Export All" (to change records you have), or
            "Import from Excel…" and then "blank template" (to add new ones).
          </li>
          <li>
            Fill or change the rows in Excel. The first column, "ID", is MyERP's
            own number for the record: it never changes, even when the name
            does. Keep the "ID" to change that record. Leave "ID" empty on a row
            to add a new record. Keep the column names in the first row as they
            are; you may delete columns you do not want to touch, and those
            fields stay as they are. Records that are not in the file are left
            as they are.
          </li>
          <li>Save the file as Excel (.xlsx) or CSV.</li>
          <li>
            Click "Actions" and "Import from Excel…", pick the file under "File
            to import" and click "Check file". MyERP reads the file, checks that
            its sheets and columns are right and that every line of a list sheet
            (such as "Units of measure") names a record of the first sheet, then
            compares each row with MyERP, with a progress bar. Nothing is saved
            yet.
          </li>
          <li>
            It then shows how many rows are new, changed or with no change, and
            a "What Changes" table of the first 10: each new or changed row with
            its code and name, and for a changed row every field that changes,
            the old value struck through and the new one after it (a list such
            as "Units of measure" says how many lines change). Rows with no
            change are passed over.
          </li>
          <li>
            Click "Import". MyERP checks each new or changed row the way the
            form does and saves it, a hundred at a time, with a progress bar and
            the time left. Keep that browser tab open until it says "Imported";
            other tabs can be used meanwhile. "Stop" stops after the rows being
            saved.
          </li>
          <li>
            If a row has a problem, the import stops: a table shows the sheet,
            the row number (as in Excel) and what is wrong, for example 'TDS
            section: 194Z is not in the TDS sections list.' The hundred rows
            with the problem are not saved, the rows after them are not tried,
            and the rows before them stay saved. Fix the row in your file and
            import the same file again: the rows already saved now match MyERP
            and are passed over.
          </li>
        </ol>
        <h3>Records with a code</h3>
        <p>
          Items ("Item number"), customers and suppliers on the Ledgers sheet
          ("Customer number", "Vendor number") and BOMs ("BOM No") also have a
          code. When a row's "ID" is empty, MyERP finds the record by its code
          and changes it, so a file whose "ID" column was cleared or dropped
          still updates the right records. A row with neither an ID nor a known
          code adds a new record (an item or BOM keeps the code you give it;
          empty takes the next number). A code never changes by import: a row
          whose "ID" belongs to one record but whose code is different is
          refused, for example "Item number: the ID 482 is the item IT-012470,
          and its item number never changes." Other masters (units, brands, item
          groups, people and the rest) have no code and are found by "ID" only.
        </p>
        <Note>
          An import saves the rows before a problem and stops there (see above);
          importing the same file again, once fixed, finishes it. Each saved
          record shows in "Activity" like a change made on the form, under your
          name. Rules that protect masters in use apply to imports too: once a
          record is in use, the fields that are locked on its form (for example
          a unit's "GST unit code" once items use it, or an item's "Stock unit"
          once it has stock entries) cannot be changed by an import either. Such
          a row is refused with the reason, for example 'GST unit code: Cannot
          change the GST unit code: this is in use (1 item).', and the import
          stops there; the fields that stay open (names, notes, "Active") can
          still be changed. Lists that come from Central (GST rates, HSN codes,
          GST unit codes, countries, PIN codes, couriers) are never changed by
          an import: a file can only pick an entry that is in them.
        </Note>
        <p>
          Anyone who can see a list can print it or download its PDF, and anyone
          who can see a master can export it. Importing needs two permissions:
          "Create and edit" and "Import from a file" under Masters. Only the
          Owner has "Import from a file" to start with; tick it on the "User
          roles" screen for any other role that should import. A file may hold
          up to 50,000 rows and 20 MB, so a whole exported list (all your items,
          say) can come back: rows you left as exported are passed over and
          shown as "with no change". "Migration Tools" imports work as before
          (see that chapter).
        </p>
      </>
    ),
  },
  {
    id: "warehouses",
    title: "Warehouses",
    summary: "A warehouse's areas, racks and bins.",
    body: (
      <>
        <p>
          A warehouse is a branch of the company: every branch holds goods
          unless it is ticked "No stock". It has areas, which are named zones
          such as Finished Goods, Receiving, Production and Despatch. Racks
          stand in an area (or straight in the warehouse), a rack holds bins,
          and a bin is a physical location where stock is kept. For example, the
          Finished Goods area of Sankrail-2 can hold five racks, each with its
          bins.
        </p>
        <h3>The default store</h3>
        <p>
          Goods need a place even in a simple office with no racks or bins, so
          every branch that holds stock has an area called "Store", marked
          "Default". You can rename it, but not disable it. Goods that come in
          go to the branch's "Receiving" area if it has one, otherwise to the
          default store; you can choose another place on the entry.
        </p>
        <h3>Say that a branch holds no stock</h3>
        <ol>
          <li>Open the company and click the "Branches" tab.</li>
          <li>Click "Edit" on the branch.</li>
          <li>Under "Stock", tick "No stock" and click "Save".</li>
        </ol>
        <p>
          The branch then shows "no stock" in the list and leaves the
          "Warehouses" screen. Untick it to bring it back with its default
          store.
        </p>
        <h3>Add racks, bins and areas</h3>
        <ol>
          <li>
            Pick the company at the top right, then click "Masters" in the top
            menu, then "Items & Stock", then "Warehouses". Each warehouse has
            its own box.
          </li>
          <li>
            Click "Add rack". The form opens in the same tab. Give the rack a
            "Name", for example R1 ("In Area" and "Notes" sit beside it on the
            same line), then click "Save"; the tab closes and the rack
            is selected in the list.
          </li>
          <li>
            Click "Add bin" beside the rack and give the bin a name, for example
            A1, then click "Save".
          </li>
          <li>
            Click "Add area", give it a name such as Despatch bay and pick what
            it is used for in "Used For" (Receiving, Storage, Production,
            Quality check, Quarantine, Packing, Despatch or Other), then click
            "Save".
          </li>
        </ol>
        <h3>Put racks in an area</h3>
        <p>
          On the rack's form, pick the area in "In Area" and click "Save"; leave
          it empty for a rack straight in the warehouse. The list then shows the
          area with its racks under it (fold it with the arrow), and "Add rack"
          on the area's row adds a rack already in that area. You can give a
          rack an area, or move it to another, at any time: its bins and their
          stock go with it. Rack names still do not repeat within the warehouse.
          An area can be disabled only after its racks are disabled or moved
          out.
        </p>
        <p>
          Names cannot repeat: a warehouse has one rack of each name, a rack has
          one bin of each name, and a warehouse has one area of each name. Use
          the arrow beside a rack to fold or show its bins. Click a rack, bin or
          area to see its details on the right, with its activity below; "Edit"
          (or a double-click) opens it. Racks, bins and areas are never deleted:
          on the form, tick "Disabled" under "Switches", and untick it to bring
          one back. A rack can be disabled only after its bins are disabled. A
          branch that has racks, bins or areas besides its default store cannot
          be ticked "No stock". To add many at once, use "Actions" at the top of
          the "Warehouses" screen (see "Import, export and print"); in the file
          a bin names its rack in "On rack / in area" and a rack names its area
          there (or leaves it blank); an area must come before its racks, and a
          rack before the bins on it.
        </p>
      </>
    ),
  },
  {
    id: "numbering",
    title: "Numbering",
    summary: "How customers, items and documents get their numbers.",
    body: (
      <>
        <p>
          The "Numbering" tab of a company shows two things: the numbers of
          masters, which are the same for every company, and the document series
          of this company.
        </p>
        <h3>Master numbers</h3>
        <p>
          Customer numbers, supplier numbers, item numbers and BOM numbers (for
          example CUST-00001) each have a prefix and a number of digits. Items
          have two series: "Item numbers (goods)" and "Item numbers (services)"
          (SER-), chosen by the item's "Item Type", so nobody picks one. Click "Edit" to
          change the prefix or digits, which applies to numbers made from then
          on, or to raise the "Last number used" so that new numbers carry on
          from your old system. It can only go up.
        </p>
        <h3>Document series</h3>
        <p>
          Every kind of document (sales invoice, purchase order, payment and so
          on) has a "Default" series, shown with its "Next Number", for example
          AO/SI/2627/00001: the company's short code, the document, the fiscal
          year (2627 is 2026-27) and a number of five digits. In the prefix,
          {" {YY}"} stands for the fiscal year as 2627 and {"{FY}"} as 2026-27;
          every fiscal year counts again from 00001. A company with a long short
          code gets fewer digits on invoices so that the number stays within 16
          characters. Click "Edit" to change the prefix and "Digits". A sales
          invoice, credit note or debit note number can be at most 16 characters
          of letters, digits, / and -, as GST requires. No two series of a
          company can share a prefix. Once a number has been given from a
          series, its prefix and digits can no longer change.
        </p>
        <h3>More than one series for a document</h3>
        <p>
          A document can have more series, for example export invoices as
          AO/EXP/2627/0001 beside the usual AO/SI/2627/00001. Each extra series
          has a rule, and the rule alone decides which series an entry takes:
          nobody picks a series on the entry. The number is given at "Submit",
          so a draft can still change its customer or branch.
        </p>
        <ol>
          <li>Click "Add Series".</li>
          <li>
            Pick the "Document", give a "Series Name" (such as Export) and pick
            "Applies When": "Branch is" a branch, "Export" (the customer or
            supplier has the GST type Overseas), "Customer or supplier is" one
            party, or "Every line's item is in item group" a group (or a group
            under it).
          </li>
          <li>Give a "Prefix" and "Digits", check the "First Number", and click "Save".</li>
        </ol>
        <p>
          Under each document the series are listed in the order their rules
          are tried, with "Default" last. The first rule that fits the entry
          gives the number; use the ↑ and ↓ buttons to change the order. Once a
          series has given a number, its rule, prefix and digits are locked;
          you can still rename it or tick "Disabled" so its rule is no longer
          tried. The Default series cannot be disabled.
        </p>
        <h3>Carrying on from old numbers</h3>
        <p>
          Click "Years" beside a series to see the last number used in each
          fiscal year. Click "Set last number" and enter the last number your
          old system used, then "Save", and new documents carry on after it. The
          number can only go up. To change many series at once, use "Actions" at
          the top of the tab (see "Import, export and print").
        </p>
      </>
    ),
  },
  {
    id: "fiscal-years",
    title: "Fiscal years",
    summary:
      "A company's financial years and their months, and locking a closed month.",
    body: (
      <>
        <p>
          Each company has its own financial years. A year runs in whole months
          and is split into monthly periods. New companies start with the years
          from the one their books begin in up to the current one, using the
          "Financial year starts in" month of the company.
        </p>
        <h3>Add a year</h3>
        <ol>
          <li>Open the company and click the "Fiscal years" tab.</li>
          <li>
            Click "Add year". The dates offered are the year after the last one.
            A year starts on the 1st of a month, ends on the last day of a
            month, and can be up to 18 months long (a first year may be longer
            than twelve months). Years of one company cannot overlap. Leave
            "Name" empty to get a name like 2026-27.
          </li>
          <li>Click "Save".</li>
        </ol>
        <h3>Lock a month</h3>
        <p>
          Click "Months" beside a year, then "Lock" beside a month that is
          closed: nothing can be entered into a locked month. Only an Owner can
          click "Unlock" to open it again. Every lock and unlock is written to
          the "Activity" column. The dates of a year cannot be changed while any
          of its months is locked. Years are never deleted: click "Edit" and
          then "Disable" to stop using one.
        </p>
      </>
    ),
  },
  {
    id: "modules",
    title: "Modules",
    summary: "Choosing which parts of MyERP a company uses.",
    body: (
      <>
        <p>
          Not every company needs every module; a trading company may not use
          Production. The "Modules" tab lists each module, what it covers, what
          it needs, and whether this company uses it. Screens for modules that
          are not used stay hidden for that company. Accounts is always on.
        </p>
        <h3>Change the modules</h3>
        <p>Only an Owner can do this.</p>
        <ol>
          <li>Open the company and click the "Modules" tab.</li>
          <li>Click "Choose modules", tick or untick, and click "Save".</li>
        </ol>
        <p>
          Some modules need others: Production and Quality need Stock. Ticking a
          module also ticks what it needs, and unticking Stock also unticks the
          modules that need it.
        </p>
      </>
    ),
  },
  {
    id: "ledger-groups",
    title: "Ledger groups",
    summary: "The tree that ledgers sit in, following Schedule III.",
    body: (
      <>
        <p>
          Every ledger sits in a group, and groups sit under other groups, as
          deep as you need. The standard groups come with MyERP and follow
          Schedule III of the Companies Act, so the balance sheet and profit and
          loss come out in the right form. Their familiar names are kept, with
          the Schedule III head shown in small print under each name.
        </p>
        <p>
          Open them from "Masters" › "Accounts" › "Ledger groups". The table
          shows each group's nature (asset, liability, income or expense), its
          Schedule III head and how many ledgers it holds. Click a group's
          ledger count to see those ledgers. Click a group's row to see its
          details (name, the group it sits under, nature, Schedule III head,
          ledgers and whether it is disabled) and its activity in the panels on
          the right. "+ Sub-group", "Edit" and "Duplicate" open the form in a
          new browser tab, so the tree stays open in the first tab; "Save" or
          "Close" closes that tab and the tree refreshes and selects the group
          ("Save" saves and stays).
        </p>
        <h3>Add your own group</h3>
        <ol>
          <li>
            Find the group it belongs under and click "+ Sub-group" on that row.
          </li>
          <li>
            Type the name, for example Export debtors under Sundry Debtors, and
            click "Save".
          </li>
        </ol>
        <p>
          The new group takes its nature and Schedule III head from the group
          above it. The form shows them, with its name and "Under", in the
          "General" box: "Nature", "Balance Sheet Head" (or "Profit And Loss
          Head" for income and expense groups), "Bill-Wise" (whether new ledgers
          in it keep bill-by-bill balances) and, on "Edit", how many
          "Ledgers" it holds. These come from "Under" and cannot be typed in;
          choose another group in "Under" and they change with it.
        </p>
        <h3>Change, move or disable a group you added</h3>
        <p>
          Click "Edit" on its row. You can rename it or choose a different group
          in "Under". Groups are never deleted: tick "Disabled" in the
          "Switches" panel and "Save" to stop using one (untick it to bring it
          back). A group can be disabled only when the groups under it and the
          ledgers in it are disabled or moved first. Nothing new can be added
          under a disabled group.
        </p>
        <Note>
          Standard groups cannot be changed or disabled, because posting rules
          rely on them.
        </Note>
        <p>
          To add many groups at once, use "Actions" and "Import from Excel…"
          (see "Import, export and print"). Write the parent's name under "Under
          group", and list a new group after the group it sits under. Standard
          groups may stay in the file as they are. "Print" and "Download PDF"
          print the tree as it is shown, so fold or unfold it first.
        </p>
      </>
    ),
  },
  {
    id: "ledgers",
    title: "Ledgers",
    summary:
      "Accounts for parties, banks, expenses and income, with opening balances.",
    body: (
      <>
        <p>
          A ledger is one account: a customer, a supplier, a bank, an expense or
          an income head. Open Ledgers from "Masters" › "Accounts" › "Ledgers"
          or the Dashboard.
        </p>
        <h3>The screen</h3>
        <ul>
          <li>
            <strong>The list on the left</strong> follows the group tree, with
            the number of ledgers and the net opening balance of each group.
            Fold groups with the arrows or "Show levels". Each group shows 25 of
            its ledgers at a time; under them, "Showing 1–25 of 4,001 ledgers in
            Sundry Creditors" and the page buttons ("‹ Previous", the page
            numbers, "Next ›") move through the rest. Type in the box above
            "Group / Ledger" to find a ledger by name, bank account number, or
            customer or vendor number (CUST-00012); every word typed must
            appear. Disabled ledgers are hidden: tick "Show Inactive Ledgers"
            under the list to see them, in A to Z order with the others in each
            group and marked "inactive". Beside each group is
            "+ Ledger", and beside each ledger "Edit" (or "View" if you may only
            look) and "Duplicate"; each opens in a new browser tab. When you
            open the ledgers of one group (from "Ledger groups"), that group and
            the ones under it show even when empty, so you can add the first
            ledger to them; "Show all groups" brings back the rest.
          </li>
          <li>
            <strong>The panels on the right</strong> show the ledger you click:
            "Ledger Details" (group, nature, opening balance with the foreign
            currency amount and rate if it has one, currency, "Bill-Wise", bank
            details, whether it is in use and disabled, notes), for a customer
            or supplier "GST And Credit", "Addresses", "Contacts" and
            "Connections" (how many orders, receipts, invoices and notes it has
            in this company, each with "All n →"), and "Opening Bills". After
            clicking a ledger, the ↑ and ↓ keys move through the list. The
            panels stay in view while the list scrolls.
          </li>
          <li>
            <strong>Activity</strong> at the bottom of the panels shows every
            change made to that ledger: who, when, and the old and new values
            (see "Change log").
          </li>
        </ul>
        <h3>Add a ledger</h3>
        <ol>
          <li>
            Click "Add ledger" at the top right, then choose the group in the
            form. Or click "+ Ledger" beside a group in the list, and the group
            is filled in. Either way the form opens, and every group can be
            picked, including ones with no ledgers yet.
          </li>
          <li>Type the name and choose the group it goes under.</li>
          <li>
            If the company uses foreign currencies, choose the ledger's
            currency.
          </li>
          <li>
            For a bank ledger, fill in the bank, account number, IFSC and
            branch. "SWIFT Code" (8 or 11 characters, like HDFCINBBXXX) is
            needed only when customers abroad pay into this account: it
            prints under "Payment Details" on sales orders and invoices to
            overseas customers.
          </li>
          <li>
            For an expense ledger, "TDS Section" is the section a purchase bill
            line booked to it deducts under (for example "194I(b)" for "Office
            Rent"). Left at "None", the line deducts no TDS unless a section is
            chosen on the bill.
          </li>
          <li>
            Open "Opening Balance", enter the opening balance (see below) and
            click "Save"; the tab closes and the ledger is selected in the list.
          </li>
        </ol>
        <h3>Fixed system ledgers</h3>
        <p>
          Every company has six ledgers that MyERP makes and posts to itself,
          for goods and bills that have not yet met, and for stock that is being
          made or is with a job worker:
        </p>
        <ul>
          <li>
            "Goods Received but Bills not Received", under Other Current
            Liabilities.
          </li>
          <li>
            "Bills Received but Goods not Received", under Other Current Assets.
          </li>
          <li>
            "Goods Delivered but Bills not Made", under Other Current Assets.
          </li>
          <li>
            "Bills Made but Goods not Delivered", under Other Current
            Liabilities.
          </li>
          <li>"Work in Progress", under Stock-in-Hand (Inventories).</li>
          <li>"Stock with Job Workers", under Stock-in-Hand (Inventories).</li>
        </ul>
        <p>
          Their panel shows "Type" as "Fixed System Ledger". Their name cannot
          be changed and they cannot be disabled, but the "Under Group" can be
          changed at any time, even after entries are posted to them, so your
          accountant can place them where they belong; past entries move with
          the ledger. Other ledgers MyERP posts to, such as "Round Off" or
          "Input CGST", show "System Ledger": they cannot be disabled, but can
          be renamed.
        </p>
        <h3>Customers and suppliers</h3>
        <p>
          A ledger under Sundry Debtors is a customer, and one under Sundry
          Creditors is a supplier. A customer or supplier is shared by all
          companies in the group: its GST details, addresses, contacts and
          credit terms are kept once, and a change made in one company shows in
          every company. Each company has its own ledger for the party, with its
          own balance, bills, credit limit and salesman (for a customer) or
          purchaser (for a supplier), so each company can have different people
          looking after the same party.
        </p>
        <p>
          Click a ledger in the list and its details show on the right in
          panels: "Ledger Details", then "GST And Credit", "Addresses" and
          "Contacts" (for a customer or supplier), with the change log,
          "Activity", below.
        </p>
        <ul>
          <li>
            To add a party another company already deals with, click "+ Ledger"
            beside Sundry Debtors or Sundry Creditors, and pick it under
            "Existing Customer Or Supplier". Its details fill in; enter this
            company's credit limit and opening balance, and click "Save".
          </li>
          <li>
            A firm that both buys from and sells to this company can have two
            ledgers here: one under Sundry Debtors and one under Sundry
            Creditors. Add the second one with "+ Ledger" beside the other
            group, and pick the firm under "Existing Customer Or Supplier".
            MyERP names it, for example, "ABC Foods (Supplier)", because two
            ledgers cannot share a name. Both ledgers share the firm's GSTIN,
            addresses and contacts, and keep their own balances. A firm cannot
            have two ledgers on the same side in one company.
          </li>
          <li>
            To add a party to more companies in one go, tick them under
            "Companies that deal with this party" and click "Save". Each ticked
            company gets a ledger for the party under the same group.
          </li>
          <li>
            A new party's name must not be used by a customer or supplier of
            another company; pick the existing one instead.
          </li>
        </ul>
        <p>
          A customer or supplier form has folding sections, one open at a time:
          "Ledger", "Opening Balance", "GST And Credit", "Addresses",
          "Contacts", "Bank Details" (suppliers only), "Documents", "Products"
          and "Labels" (customers only). Click a section's title to open it (the
          page moves so it starts at the top); the closed ones show a short
          summary. "Close" and "Save" are in the green band at the top ("Save"
          saves and stays on the form),
          "Disabled" and "Bill-Wise" under "Switches" at the right. Every
          section shows each field's name on the left with its box beside it,
          in three columns on a computer (two on a narrower window), and the
          columns line up from one section to the next; on a phone each name
          sits above its box. In the "Ledger" section, "Name" and "Under Group"
          are on the left, and the "Customer Number" (or "Vendor Number") and
          the "GSTIN" are in the right-hand column, with "Notes" across the
          bottom. The number is given
          automatically when you Save (CUST-00001, VEND-00001 and so on, running
          on across the group); a party that is a customer and a vendor (in one
          company or in different ones) has both. The number cannot be typed or
          changed on the screen, and once given it never changes. Search for a ledger by its
          number in the Ledgers list. Typing the GSTIN makes the party a
          registered one and fills in the state and PAN; the state decides the
          place of supply on invoices. "Fetch" beside it asks the GST portal for
          the name and address and fills them in (the name only when the box is
          empty or still holds the name typed in a 'Create "…"' picker). The
          registered address goes in the "Addresses" section, named after the
          party; you can rename it, for example "Head office". Its "PIN Code"
          and "City" are filled too: the city comes from the PIN list, or from
          the GST details when the PIN is not in the list yet (then use "Request
          Addition" before you save). It also warns if the GSTIN is not "Active"
          (cancelled or suspended). When the GST portal lists other places of
          business for the GSTIN (a godown, a shop, a branch office), a new
          party gets each of them as an address too, named by its town and what
          the portal calls it, for example "Thane (Warehouse / Depot)"; only the
          main place is the default for "Billing" and "Shipping". Rename or
          remove any before you save. A party that already has addresses keeps
          them as they are: a box under the GSTIN lists the portal places it
          does not have yet, with "Add these addresses". Each lookup is counted
          as "GSTIN lookup" under Admin › "GST Portal Access". If the lookup is
          not available (the key is not set, the credits are used up, or the GST
          system is down) it says so, and you enter the details by hand.
        </p>
        <p>
          An overseas customer or supplier has no GSTIN. Choose "Overseas" as
          the "GST type" and pick the "Country"; a "Tax Number" box appears
          beside it, with a line under the heading saying which number to type
          for that country ("i" after "Tax Number"). "Fetch" checks the number in a free public
          register and fills in the name and, when the party has no address yet,
          one address for "Billing" and "Shipping". It says which register
          answered and when. The registers are: the EU VAT check (VIES) for the
          27 EU countries (Germany and Spain say only whether the number is
          valid, so type the name and address yourself); HMRC for a UK VAT
          number; the Brønnøysund Register for a Norwegian organisation number;
          ABN Lookup for an Australian ABN (name, state and postcode, no
          street); and the LEI register for a 20-character LEI from any country.
          Other countries (the USA, the UAE and so on) have no free register:
          the number is kept as you type it. A Chinese Unified Social Credit
          Code is checked for typing mistakes on Save. No two parties of one
          country can share a tax number.
        </p>
        <p>
          Beside the "Name" of an overseas party, "Search LEI register" looks
          for firms of the chosen country that hold an LEI and whose name
          matches what you typed (at least 3 letters). Pick one to fill the
          name, the address and, when the "Tax Number" is empty, the LEI. Most
          smaller traders hold no LEI: then close the list and enter the details
          by hand. If the UK or Australian check is not set up yet, or a
          register is not answering, it says so and you enter the details by
          hand.
        </p>
        <p>
          The "GST And Credit" section has a row of three boxes, one per column
          (one under another on a phone): "GST" ("GST Type", "State", "PAN", "TAN"
          and, for a supplier, the "Charges GST On His Own Bill (Forward Charge)"
          tick), "Credit" ("Credit Limit", "Credit Terms", and
          for a customer "Minimum Order Value" and "Invoice Discount (%)") and "Prices, Salesman And
          Transport" ("Prices, Purchaser And Transport" for a supplier: "Price
          List", "Terms And Conditions", the salesman or purchaser and the
          "Preferred Transporter"). A customer must have its "Credit Terms"
          and "Salesman" (both marked with a red *): "Save" stops and says which
          is missing. A supplier has a second row: "TDS"
          ("Deductee Type"), "Quality" ("Extra Checks" and "Until", which only
          an Owner changes; see "Quality check lists"), and "Exports". At the bottom of the form, "Connections" shows
          this party's orders, bills and payments in the company being worked
          in, each with "All n" to open the list. Together they hold:
        </p>
        <Fields
          rows={[
            [
              "GST type",
              "Registered (regular or composition), unregistered business, consumer, SEZ, or overseas. A registered party needs its GSTIN.",
            ],
            ["Country", "For an overseas party, in place of the state."],
            [
              "Tax Number",
              'For an overseas party: its VAT number, ABN, organisation number, LEI, EIN or other tax number, as it gives it. "Fetch" checks it where a free register exists.',
            ],
            [
              "TAN",
              'A customer that deducts TDS when paying us: its TAN, as in our Form 26AS. Reports › Sales › "TDS Deducted by Customers" finds the customer in 26AS by it; a 26AS upload fills it in when the 26AS name is the customer\'s name.',
            ],
            [
              "Credit limit",
              "This company's limit for the party. Leave blank for no limit.",
            ],
            [
              "Minimum Order Value",
              'Customers only: this company\'s smallest order for the customer, in rupees before GST (freight and other charges do not count). Leave blank for no minimum. A sales order below it is put "On Hold" on Submit; see "Sales orders".',
            ],
            [
              "Invoice Discount (%)",
              'Customers only: this company\'s discount for the customer, taken off the items before GST on every sales order and sales invoice. Leave blank for none. Freight and other charges, and items ticked "No Invoice Discount", are not discounted. Sales are booked after the discount; see "Sales orders".',
            ],
            [
              "Credit terms",
              'When payment is due, picked from the "Credit terms" list shared by the group, such as 30 days or 50% advance and 50% on delivery. The words under the box spell out the parts.',
            ],
            [
              "Price list",
              'For a customer, the "Selling" price list its sales use; for a supplier, the "Buying" list. Its own prices, in the "Item Prices" section, win over the list. See the chapter "Price lists".',
            ],
            [
              "Salesman or Purchaser",
              'The person in this company who looks after the customer (Salesman) or buys from the supplier (Purchaser), from the list in "Masters" › "People & Transport" › "People". A customer offers the people ticked "Salesman", a supplier those ticked "Purchaser"; type a new name and pick \'Create "…"\' to add someone. Other companies can choose someone else for the same party.',
            ],
            [
              "Deductee Type and Transporter Declaration",
              'For a supplier. "Deductee Type" (Company, Firm or LLP, Individual or HUF, Others) sets the TDS rate; left at "From the PAN" it is read from the PAN\'s 4th letter. It is kept once for the supplier and used by every company. The TDS section comes from the item or expense ledger, not the supplier. Tick "Transporter Declaration" for a transporter with 10 or fewer goods carriages that has given its declaration with its PAN: its 194C bills then have no TDS. See "TDS" in the chapter "Purchase invoices". Below it, the box "Lower TDS Certificates" holds the supplier\'s lower or nil TDS certificates (same chapter).',
            ],
            [
              "Charges GST On His Own Bill (Forward Charge)",
              'For a supplier, in the "GST" box. Tick it only for a goods transport agency that has chosen to charge GST itself (12% or 18%): its bills are then normal bills, not reverse charge. See "Reverse charge" in the chapter "Purchase invoices".',
            ],
            [
              "Preferred Transporter",
              'For a customer (when the company has the Sales module): the transporter this company usually sends the customer\'s goods with. For a supplier (when the company has the Purchase module): the transporter that usually brings the supplier\'s goods; leave it at "By Supplier" if the supplier sends them. Picked from the company\'s own "Transporters" (or "Create" a new one). Other companies can choose their own. A purchase order takes the supplier\'s one, and you can change it there.',
            ],
          ]}
        />
        <p>
          In the "Addresses" section, click "+ Add address" for each place the
          party has: office, godown, shop. Give each a name, and tick which one
          is the default billing address and which the default shipping address;
          documents pick these first. If the party is registered in another
          state too, enter that GSTIN in "GSTIN Here" on that address, then
          click "Fetch" beside it: the address's name, state, address and PIN code
          are filled in from the GST portal, and you can change any of them.
        </p>
        <p>
          Saved addresses and contacts each show as one line: an address with
          its "Name", "Address", "State" and which default it is; a contact with
          its "Name", "Designation", "Phone", "Email" and "Type". Click "Edit"
          at the end of a line to open it, change what you need, and click
          "Done" to fold it back into a line ("Remove" takes it off). A new
          address or contact opens ready to fill in. On the last address, "Done
          &amp; New" folds it and opens a blank one for the next address. An open
          address has "Name" and "Address" (the box grows to show the whole
          address) on the left with "PIN Code" under them, and "GSTIN Here",
          "City", "State" and the "Default For" ticks ("Billing", "Shipping",
          and for an overseas customer "Notify", the notify party on export
          documents) on the right. Nothing is kept until you
          click "Save" at the top of the page.
        </p>
        <p>
          For an Indian address, click the "PIN code" box and type the PIN, or
          words of the city or state, and click the PIN you want in the list.
          The "City" and "State" boxes are then filled in for you; they are
          shown, not typed. A PIN that is not in the list is refused: click "PIN
          not in the list? Request Addition" (see the chapter "Countries and PIN
          codes"). An address saved before this rule keeps its city and state
          until you change its PIN. For an overseas party, the "Country" box is
          a type-to-search list of countries, and "Postal code" and "City" are
          typed freely. Company and branch forms still have their own "PIN code"
          and "City" boxes.
        </p>
        <p>
          In the "Contacts" section, use "Add Contact" for each person you deal
          with: the owner, the purchase manager, accounts. Type part of their
          name, phone or email. If MyERP already knows the person (as a contact
          of another customer or supplier), pick them from the list: the list
          says which parties they are already contact for, and nothing is typed
          twice. Otherwise pick 'New contact "…"' and give a name, phone and
          email. A person is kept once and shared by every party they deal for:
          the "Also Contact For" column names the others, and when you change a
          shared person's name, phone or email on one party it changes on all of
          them (a note says so when you open the line). "Designation Here" and
          "Contact Type Here" belong to this party only. A phone number belongs
          to one person: typing a number another contact already has is refused
          and names that contact, so you can pick them instead. Two people may
          share an email, such as an accounts@ mailbox. "Remove From This Party"
          takes the person off this party only. Under "Contact Type", tick what
          each person is for: "Main" (the one to call first; only one per
          party), "Accounting", "Shipping", "Purchase" or "Sales". One person
          can have several types. When MyERP sends automated emails during
          transactions, it will send each to the contacts of the right type. The
          section titles show how many addresses and contacts the party has. If
          you click "Save" while a required field in a closed section is empty,
          MyERP opens that section and points to the field.
        </p>
        <p>
          In a supplier's "Bank Details" section, click "+ Add Bank Account" for
          each account you pay it into. Type the "IFSC": MyERP fills "Bank" and
          "Branch" from it (they cannot be typed), and says so if no bank branch
          has that IFSC. Type the "Account Number", then again in "Confirm
          Account Number" (it cannot be pasted). "Account Holder" starts as
          the supplier's name. Tick "Main" on the account to pay into; with one
          account it is the main one. Click "Done" to fold the line. A supplier
          can be saved without a bank account: its section title then says
          "Missing", and "Party verification" lists it. Keep the cancelled
          cheque under "Documents".
        </p>
        <p>
          As soon as the IFSC has found its bank and the account number is
          typed (twice), the account shows "Verify Account", beside "Main"
          while the line is open and under "Check" once folded; there is no
          need to save first. A check made before saving says "Save to keep
          the check" until you click "Save". Clicking it sends ₹1 to the account through the GST
          portal connection (each check is paid for, so it runs only when
          clicked) and brings back the name the bank holds for the account. That
          name replaces "Account Holder" and cannot be changed after; the
          line shows "✓ Verified" with the date and the name that had been
          typed. If the bank's name does not look like the supplier's, it also
          shows "Name differs": check with the supplier before paying. If the
          bank cannot confirm the account, MyERP says why and nothing changes.
          Changing the account number or IFSC makes it a new, unchecked account.
          Checks are counted with the other portal calls on "Admin" › "GST
          Portal Access" as "Bank account check".
        </p>
        <p>
          In the "Documents" section, keep the papers of the customer or
          supplier: its GST certificate, PAN card, FSSAI licence, MSME / Udyam
          registration, agreements and a cancelled cheque. The section works
          once the party has been saved. Click "Add document", pick the
          "Type", give the "Number", and if the paper lapses, the renewal date
          in "Renews On". Under "Attachments", click "Choose files" or drag
          files in (PDF, images, Word or Excel, up to 10 MB each, as many as you
          need); they are saved with the document. Click a file name in the list
          to open it. To take a wrong file off, open the document, click
          "Remove" beside it and then "Save". A document is never deleted: click
          "Disable" to hide it, and tick "Show disabled documents" to see it
          again. When a paper is renewed, add the new one; the old one stays on
          record. Documents that have lapsed or lapse within 90 days are listed
          under "Needs your attention" on the Dashboard.
        </p>
        <p>
          In the "Products" section, say which items may be sold to this
          customer or bought from this supplier. While the list is empty, any
          item can be. Once you add products (type in "Add Product" and pick the
          item), only those items are offered on quotations, orders and bills,
          plus any item with "Offer to all" ticked. Click "Remove" on a row to
          take an item off; remove every row to allow any item again. A disabled
          item, or one with "Allow sales" (customers) or "Allow purchase"
          (suppliers) unticked, stays off even when it is listed. Prices are not
          kept here. The section also shows "Their Item Name" and "Their Item
          Code" for each listed item, as set on the item under "Customer And
          Supplier Names"; they are read only here. Click "Actions" above the
          table, then "Print" or "Download PDF", for this party's item list with
          their names and codes.
        </p>
        <p>
          The "Labels" section, which only customers have, is empty for now. It
          will hold the label format for each item the customer buys (one format
          for this customer and item A, another for item B), used when labels
          are printed for a despatch.
        </p>
        <p>
          Clicking a party shows its details, addresses and contacts in the
          panels on the right.
        </p>
        <h3>Opening balances</h3>
        <p>
          The opening balance is the balance on the date the company's books
          begin, shown as "As At". Enter the "Amount" and choose "Dr/Cr" on the
          same line. For a ledger in a foreign
          currency, enter the amount in that currency and the rate; the rupee
          amount is worked out for you.
        </p>
        <p>
          For every ledger, the opening balance is in the "Opening Balance"
          section. Tick "Bill-Wise" under "Switches" at the right (customers and
          suppliers have it ticked from the start) and enter each unpaid bill
          with its reference, date, due date and amount. The opening balance is
          then the total of the bills. Bills must be dated before the books
          begin.
        </p>
        <Note>
          Ledgers are never deleted, so past entries always have their account.
          When a ledger (or a customer or supplier) is no longer needed, click
          "Edit", tick "Disabled" under "Switches" and "Save"; it then cannot be
          used in new entries. Untick it to bring it back.
        </Note>
        <Note>
          Once a ledger, customer or supplier is in use, a line at the top of
          its form says what uses it, and its key fields are greyed: "Currency" and the "Bill-Wise" tick on a ledger, and
          "GST type", "GSTIN", "PAN" and "State" on a customer or supplier.
          Everything else stays open, including the name, credit terms and
          "Disabled".
        </Note>
        <Note>
          A ledger in use can still move to another group, but only within the
          main group it belongs to, such as "Sundry Creditors" or "Bank
          Accounts". A supplier under "Sundry Creditors" can move to a group you
          made under it, such as "Sundry Creditors - Tea", and back; it stays a
          supplier with the same vendor number and bills. "Under Group" then
          lists only those groups, with the line "In use: can move only to
          Sundry Creditors or a group under it." Moving it anywhere else, such
          as to "Duties & Taxes", is refused, because the entries already made
          are reported under its main group.
        </Note>
        <p>
          To change many at once, use "Actions" at the top of the screen. See
          the chapter "Import, export and print".
        </p>
      </>
    ),
  },
  {
    id: "transporters",
    title: "Transporters",
    summary:
      "The couriers and road transporters you send goods with, such as a B2C and a B2B account with Delhivery.",
    body: (
      <>
        <p>
          A transporter is a courier, an aggregator such as Shiprocket, an
          airline or a road transporter that carries your goods. MyERP also
          keeps one list of couriers for everyone (Delhivery, Blue Dart, DP
          World and Shiprocket to start with), which gives the tracking page,
          the tracking number check and which PIN codes a courier serves. A
          transporter can point at one of those, or stand alone when it is not
          in the list, such as a local road transporter. One courier can have
          more than one transporter, for example "Delhivery B2C" for parcels and
          "Delhivery B2B" for heavier freight, because each has its own rates.
          This screen shows only for a company that uses the Sales module.
        </p>
        <p>
          On a transporter's line, "Preferred By" on the right shows how many
          customers and suppliers have it as their "Preferred Transporter" (see
          the chapter "Ledgers"). Such a transporter, or one on a submitted
          purchase order, counts as in use, so its courier and service stay
          locked, but you can still disable it: customers keep it and it is no
          longer offered to others.
        </p>
        <h3>Add a transporter</h3>
        <ol>
          <li>
            Pick the company at the top right, then click "Masters" in the top
            menu, then "People & Transport", then "Transporters".
          </li>
          <li>Click "Add transporter". The form opens in the same tab.</li>
          <li>
            Fill in the form (see below) and click "Save"; the tab closes and
            the new transporter is selected in the list.
          </li>
        </ol>
        <p>
          The list shows 25 transporters a page; "Showing 1–25 of …" and the
          page buttons under it move through the rest. Type in the boxes above
          the headings to search a column, click a heading to sort by it (click
          again for Z to A), and pick the columns you want with "Actions" ›
          "Choose Columns…" ("City", "Phone", "Contact Person", "Email" and
          "Notes" can be added). Disabled transporters are hidden until you tick
          "Show Inactive Transporters", which shows them in A to Z order with the
          others. The "Transporter" boxes on orders,
          receipts, delivery notes, invoices and stock entries, and "Preferred
          Transporter" on a customer or supplier, look the transporter up as you
          type: they show the first 50, so type part of a name or GSTIN to find
          any other.
        </p>
        <p>
          Click a row in the list to see that transporter's details on the
          right, with its activity below. To change one, click "Edit" on its row
          (or double-click the row); "Duplicate" starts a new one as a copy.
          Each opens the form.
        </p>
        <Fields
          rows={[
            [
              "Name",
              'What the transporter is called on screens, for example "Blue Dart B2B". Each name is used once per company.',
            ],
            [
              "GSTIN",
              "Required. It is the Transporter ID on an e-way bill. The state is read from its first two digits. A courier with a B2C and a B2B account uses the same GSTIN on both.",
            ],
            [
              "Courier",
              'The courier in MyERP\'s list. Pick it, or choose "Not in the list" for a transporter that is not there; you can then write a "Note to MyERP", and the MyERP team sees the transporter and can add it to the list for everyone.',
            ],
            [
              "Service",
              '"B2C (parcel / express)", "B2B (freight)" or "Aggregator" (Shiprocket).',
            ],
            [
              "Contact",
              `The contact "Person", "Phone" and "Email", on one row. The transporter's pickup details come from the sales invoice, so there is no address here.`,
            ],
            [
              "Account Code",
              "Your account or customer code with the transporter, the code it gave you, to find the account on their bills.",
            ],
            ["Notes", "Anything worth knowing."],
          ]}
        />
        <p>
          The pickup address and other details a booking needs come from the
          sales invoice, not from this form. When the courier you picked lists
          credentials, the form shows an "API Credentials" box with one entry
          for each, where you put your own login with that courier. A secret is
          stored locked and is never shown again: it appears as "Saved" with a
          "Change" button, and leaving it alone keeps it. Each company has its
          own credentials, "Duplicate" does not copy them, they are left out of
          the Excel file, and the activity log shows only the date they were
          saved, never the values. With the login saved, a courier that MyERP
          can talk to sends its tracking to the sales invoices once a day by
          itself (see "Sales invoices"). Once a shipment has been entered
          against a transporter, its "Courier" and "Service"
          cannot be changed. The name, GSTIN and notes can still be corrected. A
          transporter in use shows a line "In use: ..." at the top of its form
          and those two fields are greyed. Transporters are
          never deleted: on the form, tick "Disabled" under "Switches" to stop
          offering one, and untick it to bring it back.
        </p>
        <p>
          To add or change many transporters at once, use "Actions" at the top
          of the screen (see "Import, export and print"). In the file, "Courier
          in MyERP's list" is the courier's name as in MyERP's list, for example
          "Delhivery", and can stay empty; "GSTIN" must be filled.
        </p>
      </>
    ),
  },
  {
    id: "fixed-assets",
    title: "Fixed assets",
    summary:
      "The company's register of machines, vehicles and other assets: where each stands, when it was put to use, and its status.",
    body: (
      <>
        <p>
          Keep here one line for every machine, vehicle or other asset the
          company owns. Assets belong to one company and are kept apart from
          items. Pick the company at the top right, then click "Masters" in the
          top menu, then "Accounts", then "Fixed assets". The menu line shows
          only when the company has the "Fixed assets" module ticked (Admin ›
          Company). Everyone who may see masters sees the list; only an Owner
          adds, changes or disables an asset.
        </p>
        <p>
          The list shows each asset with its "Asset No", "Asset Name", "Asset
          Group", "Branch · Place", the day it was "Put To Use" and its
          "Status". Search under any heading, sort by clicking a heading, and
          pick more columns with "Choose Columns…". Click a row to see its
          details and Activity on the right; "Open" and "Duplicate" open the
          form.
        </p>
        <h3>The form</h3>
        <ul>
          <li>
            "Asset No" (at the right of "Asset Name") is given on Save (FA-00001, one series for the group).
            "Asset Name", "Group" and "Branch" are required. The same
            name, or the same "Serial No", cannot be entered twice in a company.
          </li>
          <li>
            "Group" (the asset group) is a ledger under Fixed Assets, such as "Plant &amp;
            Machinery" or "Vehicles" (type a new name and click 'Create "…"' to
            add one). The asset's bills will post straight to this ledger, also
            while it is being installed. Once a bill names the asset, its "Asset
            Group" is locked.
          </li>
          <li>
            "Place" (the line or room), "Make · Model", "Serial No", "Supplier"
            (from the company's suppliers) and "Custodian" (who looks after it)
            help find the asset.
          </li>
          <li>
            "Bought On", "Put To Use On" and "Status" ("Being Installed", "In
            Use", "Sold", "Scrapped"). An asset "In Use" needs its "Put To Use
            On" day, which cannot be before "Bought On". "Opening Cost ₹" is
            only for an asset bought before the books began in MyERP; the cost
            of a newer asset comes from its bills.
          </li>
          <li>
            Tick "Not Eligible for GST Input" for an asset whose GST cannot be
            claimed back (blocked credit under CGST section 17(5)), such as a
            motor car or works for a building. The GST on its bills, and the
            IGST on its bill of entry, then goes onto the asset's cost with the
            rest of the line instead of "Input CGST", "Input SGST" or "Input
            IGST", and stays out of "ITC to Claim in 3B" in GSTR-2B
            Reconciliation. Once a bill is booked to the asset the tick is
            fixed (grey), so its cost and its bills always agree.
          </li>
          <li>
            Once saved, add the installation certificate, the invoice copy or
            photos under "Attachments". The "Disabled" tick on the right hides
            the asset from the list (tick "Show Inactive" to see it).
          </li>
        </ul>
        <p>
          Nothing is posted to the books from this screen. An asset can be
          ordered on a purchase order (see "Purchase Order") and is billed on a
          purchase bill without goods receipt: a line that picks the asset
          (the machine, its freight, erection or any other cost) is booked
          straight to its "Asset Group" ledger. The "Cost Built Up" box on the
          asset lists every submitted bill that added to it, with the "Opening
          Cost" if any, and "Cost ₹" is their total; a cancelled bill drops out.
          Open purchase orders still to be billed show there too, marked "On
          Order" with the amount ordered in grey; they never count in the cost.
          Once a bill names the asset, its "Asset Group" is locked. An imported
          asset is billed in the supplier's currency and cleared on a bill of
          entry made from that bill; the customs duty (BCD, SWS, other) is added
          to its cost too, and shows in "Cost Built Up" with the bill of entry's
          number. Depreciation comes later. "Actions ▾" holds "Import from
          Excel…", "Export All", "Export Filtered", "Print" and "Download PDF"
          (see "Import, export and print").
        </p>
      </>
    ),
  },
  {
    id: "insurance-policies",
    title: "Insurance policies",
    summary:
      "The company's marine, fire and stock policies, the cover left on each, and the top-ups that refill it.",
    body: (
      <>
        <p>
          Keep here every insurance policy the company holds: marine policies
          for goods moving inland or exported, and fire and stock policies. A
          marine policy is an open policy. Each order whose goods travel under
          it uses up part of its sum insured, and the insurer tops it up with an
          endorsement when it runs low. Policies belong to one company; pick the
          company at the top right, then click "Masters" in the top menu, then
          "Accounts", then "Insurance policies".
        </p>
        <p>
          The list shows each policy with its "Total Cover" and, for a marine
          policy, the "Balance" left; a balance shown in red is below the
          policy's alert. Click a row to see its summary and Activity on the
          right. "Add policy", "Open" and "Duplicate" open the form in a new
          browser tab.
        </p>
        <h3>The form</h3>
        <ul>
          <li>
            "Policy No.", "Insurer" (the insurance company, picked from the
            company's suppliers; type a new name and click 'Create "…"' to add
            it), "Type", "Valid From" and "Valid To" are required.
            The same policy number cannot be entered twice in a company.
          </li>
          <li>
            For a marine policy: "Covers" (purchases, sales or both), "Limit per
            Transit" (an order above it is flagged), "Insured Value" (the
            invoice value, or the invoice value plus 10%) and "Default For" (new
            orders start with this policy; only one policy is the default for
            purchases, and one for sales).
          </li>
          <li>
            Under "Sum Insured and Top-ups", give the "Sum Insured" when the
            policy was issued and its "Premium"; "Total Cover" shows beside them. Each time the insurer tops up the cover, click "+ Add
            Top-up" and fill in the "Date", "Endorsement No.", "Cover Added" and
            "Premium". "Total Cover" is the starting sum plus every top-up.
          </li>
          <li>
            "Alert Below ₹": when a submitted order takes the
            balance below this amount, Owners and Accountants get a notice under
            the bell asking for a top-up. "When Cover Runs Out" is either "Warn,
            keep insuring" (orders go on, with a warning on the order) or "Stop
            until topped up" (an order the balance cannot cover cannot be
            submitted until the top-up is added).
          </li>
          <li>
            "Send To" and "Copy To" under "Daily Declaration" are the insurer's or broker's
            email addresses for the daily list of insured orders, which is being
            built next.
          </li>
          <li>
            Once the policy is saved, add its copy and the endorsements under
            "Attachments". The "Disabled" tick on the right stops the policy
            being offered on new orders.
          </li>
        </ul>
        <p>
          The balance is the "Total Cover" less the insured value of every
          submitted purchase order naming the policy (cancelled orders give
          their cover back). Once an order names a policy, its "Insurer" and
          "Type" are locked; the number, dates, cover and top-ups
          stay open.
        </p>
        <p>
          "Actions ▾" holds "Import from Excel…", "Export All", "Export
          Filtered", "Print" and "Download PDF" (see "Import, export and
          print"); the top-ups go on a sheet of their own.
        </p>
      </>
    ),
  },
  {
    id: "stock-check",
    title: "Stock check",
    summary:
      "Which items of a branch will fall below their safety stock, and draft purchase orders to refill them.",
    body: (
      <>
        <p>
          Open "Entry", then "Planning", then "Stock Check". It looks at one
          branch and lists the items whose "Stock Planning" line there (see the
          chapter "Items") says "Purchase" and that will fall below their
          "Safety Stock". Nothing is posted and nothing is sent: it only makes
          draft purchase orders when you ask.
        </p>
        <ol>
          <li>
            Pick the "Branch". "Show" is "Below Safety Stock" (only the items
            that are short) or "All Planned Items". "Item Group" narrows the
            list. "Check Now" works the figures out again.
          </li>
          <li>
            For each item the columns are: "In Stock" (what the branch holds
            now; goods in its "In Transit" place do not count yet), "Reserved"
            (still to deliver on the branch's sales orders, drafts included,
            draft stock transfers out of it and draft own use), "Incoming"
            (still to receive on the branch's purchase orders, drafts included,
            and stock transfers coming to it, drafts and those on the road),
            "Expected" (In Stock − Reserved + Incoming, in red when below the
            safety stock), "Safety" and "Max Stock". These are in the item's
            default unit.
          </li>
          <li>
            "Suggested" is how much to buy so the branch is back at "Max Stock"
            (or at the safety stock when that is empty), in the item's purchase
            unit, rounded up to the "Minimum order qty" in whole steps of it.
            For example 2,580 Packets is 107.5 Cartons of 24; with a minimum of
            24 Cartons it becomes 120 Cartons. You can change it.
          </li>
          <li>
            Items are grouped by supplier: the item's "Preferred supplier" to
            start with, with its lead time and the date the goods should come
            by. Pick another supplier on a line to change it; "Rate ₹" is that
            supplier's rate from its Supplier Prices or buying price list. An
            item with no supplier is listed at the end until you pick one.
          </li>
          <li>
            Tick the lines to order and click "Create Purchase Orders". One
            draft order is made per supplier, with the supplier's credit term,
            transporter and purchaser, and "Expected Delivery" today plus the
            longest lead time. Open each one from the note at the top, check it
            and click "Submit" as usual.
          </li>
        </ol>
        <Note>
          Draft orders count as "Incoming" at once, so a check run again never
          orders the same goods twice. A cancelled order counts for nothing. A
          draft or open manufacturing order counts its materials still to issue
          as "Reserved" and what it will make as "Incoming". Items the branch
          makes are not ordered from this screen yet; that comes next with
          manufacturing orders.
        </Note>
        <h3>To Transfer</h3>
        <p>
          Items whose Stock Planning line at the branch says "Transfer" from
          another branch are listed under "To Transfer", grouped by the branch
          they come from, with its "Transfer Days" and the date they would
          arrive by. The figures are the same as for "To Buy". "Suggested" is in
          the item's sales unit, rounded up to whole units; there is no minimum
          order. "Free at Source" is what the source branch has: its In Stock −
          Reserved, in red when it is less than the quantity.
        </p>
        <p>
          Tick the lines and click "Create Stock Transfers": one draft stock
          transfer is made per source branch, with "Arrives On" today plus
          the Transfer Days. The source's stores open it, check it and click
          "Dispatch" (see "Stock transfers"). A source short of stock is only a
          warning: the draft counts as "Reserved" there, so that branch's own
          check buys or makes more. A source with another GSTIN cannot send by
          transfer (that is a sale), so its lines cannot be ticked. The drafts
          made and not yet dispatched are listed below the lines.
        </p>
        <h3>Daily run</h3>
        <p>
          The "Daily Run" box at the right sets the check to run by itself every
          morning. Tick "Run every morning and make draft purchase orders and
          stock transfers" and pick the hour in "Run At" (07:00 to start with).
          Only someone who may change masters can change it. At that hour, for
          every branch of the company with Stock Planning lines, it does what
          "Create Purchase Orders" does for every short item that has a
          supplier: one draft per supplier, with the note "Made by the daily
          Stock Check", and what "Create Stock Transfers" does for every short
          item to transfer. The Purchase people and the stores get a bell notice
          naming the drafts and any item with no Preferred Supplier; clicking it
          opens this screen for that branch.
        </p>
        <p>
          The drafts are never sent by themselves: open each one from "Draft
          Purchase Orders Made by Stock Check", check it and Submit it. A draft
          nobody has submitted still counts as "Incoming", so the next morning
          does not order it again. "Recent Runs" lists the last runs of the
          branch, daily or by hand, and what each made.
        </p>
      </>
    ),
  },
  {
    id: "stock-transfers",
    title: "Stock transfers",
    summary:
      "Goods sent from one branch to another of the same company and GSTIN: Draft, Dispatch, In Transit, Receive.",
    body: (
      <>
        <p>
          A stock transfer moves goods between two branches of the company that
          have the same GSTIN. It moves only our own goods, not a customer's
          ("Customer Provided" items). Open "Entry", then "Stock", then "Stock
          Transfer". The list shows every transfer with "From", "To", "Value ₹"
          and "Status"; "Show" picks Draft, In Transit, Received or Cancelled.
          "Entry" shows "Stock" when the company uses the Stock module and your
          role may see stock.
        </p>
        <p>
          The list shows 25 transfers a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the transfers, not just this page: dates as they show (25-08-2026,
          08-2026 or Aug), amounts with or without commas. Click a heading to
          sort by it, again to reverse. Print or Download PDF under "Actions"
          holds every entry found, on all pages.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>Click "New Transfer".</li>
          <li>
            Pick the "From Branch" and, if the goods should come only from one
            area, the "From Area" ("Whole branch" otherwise). Pick the "To
            Branch" and the "To Area" the goods go to on receipt ("Default
            store" otherwise). A branch with another GSTIN is refused: that move
            is a sale in GST law (a tax invoice and a matching purchase), not a
            transfer.
          </li>
          <li>
            Give the "Transfer Date", and if you know them "Arrives On" (the expected arrival),
            "Transporter" ("Own vehicle" if none), "Vehicle No", "E-way Bill No"
            and a "Reason".
          </li>
          <li>
            Add the items with "Qty" and "Unit". "Free at From" shows what the
            From branch or area has free, in red when it is less than the
            quantity.
          </li>
          <li>
            Click "Save". The bins and batches are picked by the same rule as
            pick lists (earliest expiry first, held batches never) and show in
            "Taken From (bin · batch)". A draft already counts in the Stock
            Check: "Reserved" at From and "Incoming" at To.
          </li>
        </ol>
        <h3>Dispatch</h3>
        <p>
          Click "Dispatch" when the goods leave. The transfer gets its number
          (ST/...), the bins and batches are picked again with the stock as it
          is then, and the goods leave those bins at their FIFO cost. They now
          sit in the To branch's "In Transit" place at that same value. The
          books get nothing: both branches keep the company's one Stock Ledger,
          and the branch-wise stock value shows where the goods are. If there is
          not enough stock, a popup lists each short line with "Go to line"; the
          draft is kept. Packages taken whole move with the goods; an opened
          package stays at From. "Print" gives the Delivery Challan (items, HSN,
          quantity, value at cost, e-way bill number, "Not for sale: branch
          transfer").
        </p>
        <h3>Receive</h3>
        <ol>
          <li>When the goods arrive, open the transfer and click "Receive".</li>
          <li>
            For each bin and batch sent, give what came in "Received" and the
            place it goes in "Put Into" (the To Area or the default store to
            start with). Give "Received On".
          </li>
          <li>
            If less came than was sent, give the "Shortfall" (why less came). What did
            not arrive goes out of stock as a transit loss: Dr Stock Adjustment,
            Cr Stock, at its cost.
          </li>
          <li>Click "Receive". The lines show "Received" or "Short".</li>
        </ol>
        <p>
          The "Stock Posting" section shows each step, Dispatch and Receive,
          with what moves in the stock ledger and in the books: on a draft what
          will happen, afterwards what did.
        </p>
        <Note>
          "Cancel" drops a draft, or puts the goods of a transfer still in
          transit back into their bins at From. A received transfer cannot be
          cancelled: use "Create ▾", "Transfer back (send goods back)", which
          opens a new transfer the other way. Files such as the e-way bill go in
          "Attachments" at the right, also after Dispatch.
        </Note>
        <p>
          A submitted transfer also shows "Stock Entries": each line out of the
          From bins, into and out of In Transit, and into the To bins, with
          batch, quantity, rate and value (see Goods receipts, "Stock Entries").
        </p>
      </>
    ),
  },
  {
    id: "bill-and-hold",
    title: "Bill and Hold: goods bought for a customer and kept for them",
    summary:
      "Goods we buy for one customer, bill to them and keep at our factory as their own item, all from the purchase receipt.",
    body: (
      <>
        <p>
          Some goods are bought only for one customer, billed to them and never
          sent: they stay at our factory as the customer's own goods, under
          their own "Customer Provided" item, which their BOMs use. MyERP does
          the paperwork for this by itself.
        </p>
        <ol>
          <li>
            Once, on our purchased item, set "Main Fulfilment" to "Purchase for
            Customer (Bill and Hold)" and, under "Sales", in the "Sale And CA
            Stock" box pick the "CA Item": the customer's
            own item (see "Items").
          </li>
          <li>
            Enter the customer's order as a Sales Order. An order holding such
            an item is "Bill and Hold" by itself: there is no tick for it. As
            soon as such an item is on a line, a green "Bill and Hold" note
            appears under the order's details and the line shows a "Bill and
            Hold" tag; every item on it must be one bought for this customer,
            and an order that also has goods to be sent is refused: put those on
            an order of their own. On "Submit" no pick list is made. Our free
            stock of the item is used first (what other orders, transfers and
            manufacturing orders have not already claimed, plus what is coming
            on open Purchase Orders); a draft Purchase Order for only the rest
            is made for the item's Preferred Supplier, tied to the order, and
            none when stock covers it all. The order's "Shortages Planned on
            Submit" box says how much comes from stock: hold that part with
            "Bill and Hold Now". Check the Purchase Order and submit it as
            usual. You may raise its quantity (say buy 200 for an order of 100):
            only what the order wants is held for the customer, the rest stays
            our own stock.
          </li>
          <li>
            When the goods come, make the Purchase Receipt (Goods Receipt) as
            usual, with bins, batches and bags. Its "Submit" also makes and
            submits, at once:
            <ul>
              <li>
                a Delivery Note marked "Bill and Hold": nothing leaves, so there
                is no transporter and no e-way bill;
              </li>
              <li>
                the customer's Stock Receipt of their own item, in the same bins
                with the same batch numbers. The bags keep their numbers (PK-…)
                and become the customer's, so the labels already on them stay
                right: they carry both codes;
              </li>
              <li>a draft Sales Invoice, for you to check and "Submit".</li>
            </ul>
            The receipt shows a green note with links to all three.
          </li>
          <li>
            If this cannot be done (for example a batch is held in quality
            check, a ledger is missing, or the person submitting may not submit
            sales entries), the receipt still goes in, a note on it says why,
            and the Sales people get a bell notice. Put it right, then press
            "Bill and Hold Now" on the Sales Order: it does the same from our
            stock of the order's items.
          </li>
          <li>
            The Purchase Invoice is entered whenever the supplier's bill comes,
            before or after the Sales Invoice.
          </li>
          <li>
            When the Sales Invoice is submitted, the "Email Customer" box opens
            on it, filled in: the customer's contacts, the salesman and you in
            "CC", the subject, a few lines saying the goods are billed and kept
            for them, a table of the goods with both codes, batch, quantity and
            bags, and their total held with us now. "Attached" has the invoice
            and the "Held Stock Statement", each with a tick. Change what you
            like and press "Send". Nothing goes out until you do.
          </li>
          <li>
            "Cancel" closes the box: the invoice then shows "Not mailed yet",
            and its "Email Customer" button opens the same mail later. Once
            sent, the invoice shows who it went to, and the mail is written to
            the invoice's activity.
          </li>
        </ol>
        <p>
          The "Held Stock Statement" (also under "Print ▾" on such an invoice)
          opens with "All Your Goods With Us": one line for every item of this
          customer in our stock, both their Bill and Hold goods and the goods
          they sent us themselves ("How It Came"), with the number of "Lots",
          "Held Since" and the total "Held Now". Below it, "Lots Held" lists
          each Bill and Hold lot we still hold: "Received On", the Stock Receipt
          and invoice, the item (theirs, with our code), batch, what came, what
          is "Held Now" and "Days Held". What has been used since is taken from
          the oldest lots first.
        </p>
        <p>
          The Stock Receipt made this way shows "Made with Delivery Note …" and
          has no "Cancel" of its own. To undo, cancel the Sales Invoice, then
          the Delivery Note: that takes the Stock Receipt back too and the bags
          are ours again. It is refused once the customer's goods have been
          used, for example on a Manufacturing Order.
        </p>
      </>
    ),
  },
  {
    id: "goods-stay-in-place",
    title:
      "Goods Stay in Place: selling stock to our other company without moving it",
    summary:
      "One company of the group sells stock to another at the same premises: one Sales Invoice, and the other company's Purchase Order, Goods Receipt and Purchase Invoice are made by themselves, with the goods in the same bins.",
    body: (
      <>
        <p>
          Sometimes stock passes from one of our companies to the other while it
          stays where it is: a sales bill in one company and a purchase bill in
          the other. MyERP makes the other company's entries by itself. First,
          an Owner sets up "Group Companies and Shared Premises" once (see that
          chapter): both companies as each other's customer and supplier, and
          the two branches at the same address paired.
        </p>
        <ol>
          <li>
            In the selling company, make a Sales Order to the other company and
            tick "Goods Stay in Place". Only an Owner sees the tick, and only
            once the customer picked is one of our group companies (found by
            GSTIN); for any other customer it is not shown. It takes
            no charges. On "Submit" (Owner only) MyERP picks the goods by the
            usual rule (earliest expiry first) and makes the draft Delivery
            Note; no pick list goes to the stores. If the branch does not have
            all of it free, Submit says which line is short.
          </li>
          <li>
            Open the Delivery Note. It has no transporter and needs no e-way
            bill. Check the bins, batches and bags, change them if need be, and
            "Submit". The draft Sales Invoice is made at once.
          </li>
          <li>
            Check the Sales Invoice and "Submit" it (Owner only); make the
            e-invoice as usual. With it, in the other company, MyERP makes and
            submits: a Purchase Order at the invoice's rates; a Goods Receipt
            into the same bins of the paired branch (a bin it does not have yet
            is added with the same area, rack and bin names), with the same
            batches, and the same bag numbers so the labels stay right and the
            bag can be followed by one number in both companies; and a Purchase
            Invoice whose bill number, date and total are the invoice's. The
            invoice's PDF is attached to the receipt and the bill. The invoice
            shows a green note with links to all three, and each of them says
            which invoice made it.
          </li>
          <li>
            If something is missing in the other company (for example its item
            group ledgers), the invoice is not submitted and the message says
            what to set.
          </li>
          <li>
            To undo, cancel the Sales Invoice: the other company's Purchase
            Invoice, Goods Receipt and Purchase Order are cancelled with it.
            This is refused once the other company has used, moved or sold any
            of the goods. Then the Delivery Note can be cancelled as usual. The
            other company's entries cannot be cancelled on their own.
          </li>
        </ol>
      </>
    ),
  },
  {
    id: "customer-stock",
    title: "Customer's goods: stock receipt and stock delivery",
    summary:
      "A customer's own goods coming in for job work and going back unused. Quantity only, held as that customer's stock.",
    body: (
      <>
        <p>
          Some goods in the warehouse are not ours: a customer sends their own
          tea to be packed, or their own pouches to pack it in. These are items
          marked "Customer Provided" on the item. They come in on a "Stock
          Receipt" and, if they go back unused, leave on a "Stock Delivery".
          Open "Entry", then "Stock", then "Stock Receipt" or "Stock Delivery".
          Each has its own list with "Show" (Draft, Submitted, Cancelled) and a
          search box over every column.
        </p>
        <p>
          Nothing is ever posted to the books for these goods: they are counted
          in quantity only. They are held as that customer's stock, apart from
          ours and from every other customer's. A delivery, or any other entry
          that takes them out, takes only what that customer has. A Stock
          Transfer does not take a customer's goods.
        </p>
        <p>
          The list shows 25 entries a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          entries, not just this page: dates as they show (25-08-2026, 08-2026
          or Aug), amounts with or without commas. Click a heading to sort by
          it, again to reverse. Print or Download PDF under "Actions" holds
          every entry found, on all pages.
        </p>
        <h3>Stock Receipt</h3>
        <ol>
          <li>Click "New Stock Receipt".</li>
          <li>
            Pick the "Customer" first: whose goods are coming in. Only customers
            who have "Customer Provided" items are listed, with how many they
            have. Then pick the "Branch" and, if you like, the "Area" where the
            goods go ("Receiving area or default store" otherwise). Give the
            "Date", the "Challan No" (the customer's challan number) and "Challan Date", the
            "Transporter" ("By Customer" if they brought it), "Vehicle No",
            "E-way Bill No", who "Received By" and a "Reason", such as the job
            work order. If the goods answer a Material Request to Customer, pick
            it under "Request" (only the customer's submitted requests
            with something still pending are listed): the lines fill in with the
            pending items, and you give their bins and bags as usual.
          </li>
          <li>
            Add the items with their "Unit". Only that customer's "Customer
            Provided" items are listed (each item names its customer in Masters
            › Items); until a customer is picked the item box reads "Pick the
            customer first". Changing the "Customer" after adding items asks
            before it removes those lines. Each item is put away as on a Goods
            Receipt: under "Put away into bins" give the "Bin" (empty means the
            Area above), the "Batch No" for an item that keeps batches (pick
            one, or type the customer's lot number and pick 'New batch "…"' with
            its "Mfg Date" and "Expiry"), and the "Packages", "Package Type" and
            "Qty per Package", which are a must. Bags of another weight go on
            another row ("+ Add bin"). The line's "Qty" is worked out from its
            rows. "Done" folds the rows into one line; "Edit bins" opens them
            again.
          </li>
          <li>
            Click "Save" to keep a draft, or "Submit". Submit gives the number
            (SR/...), makes the batch if it is new, and puts the goods in as
            that customer's stock. Each bag gets its own number (PK-...),
            holding its row's "Qty per Package".
          </li>
        </ol>
        <p>
          "Print ▾" gives the "Receipt Slip" (what came, where it was put, bags)
          and the "Bag Labels", on a label printer (100 × 50 mm or the small 38
          × 25 mm, which names the customer) or an A4 sheet. The "Packages" box
          lists every bag; tick some to print only their labels. "Create ▾",
          "Stock Delivery (send goods back)" opens a delivery for the same
          customer.
        </p>
        <h3>Stock Delivery</h3>
        <ol>
          <li>Click "New Stock Delivery".</li>
          <li>
            Pick the "Customer" first, as on the receipt. Then pick the "Branch"
            and, if the goods should come from one area only, the "Area" ("Whole
            branch" otherwise). Give the "Date", "Transporter", "Vehicle No",
            "E-way Bill No", who "Handed By" and the "Reason".
          </li>
          <li>
            Add the items: only that customer's items are listed. "Customer's
            Stock" shows what that customer has at the branch, in red when it is
            less than the quantity.
          </li>
          <li>
            Click "Save". The bins and batches are picked from that customer's
            stock by the usual rule (earliest expiry first, whole bags by their
            numbers) and show in "Taken From (bin · batch)". Click "Submit" when
            the goods leave; they are picked again with the stock as it is then.
            If the customer has too little, a popup lists each short line with
            "Go to line" and the draft is kept.
          </li>
        </ol>
        <p>
          "Print ▾" gives the "Delivery Challan", marked "Returned to owner, not
          a sale", with the e-way bill number.
        </p>
        <Note>
          "Cancel" drops a draft. On a submitted receipt it takes the goods out
          of the customer's stock again, which is refused once any of them has
          been used or sent back (cancel that entry first); on a submitted
          delivery it puts the goods back in the bins they came from. Files such
          as the customer's challan go in "Attachments" at the right, also after
          Submit.
        </Note>
        <p>
          A submitted entry shows "Stock Entries": each line, bin and batch,
          with the quantity only, marked "Not our stock".
        </p>
      </>
    ),
  },
  {
    id: "own-use",
    title: "Own use",
    summary:
      "Our own stock used inside the company (office, canteen, maintenance, R&D, damaged): out of stock at cost, charged to an expense ledger.",
    body: (
      <>
        <p>
          Own Use takes our own goods out of stock when they are used inside the
          company rather than sold: tea for the office pantry, material for
          maintenance or R&amp;D, goods damaged and thrown away. Open "Entry",
          then "Stock", then "Own Use". The list shows each entry with "Branch",
          "Items", "Reason", "Cost ₹" and "Status".
        </p>
        <p>
          The list shows 25 entries a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          entries, not just this page: dates as they show (25-08-2026, 08-2026
          or Aug), amounts with or without commas. Click a heading to sort by
          it, again to reverse. Print or Download PDF under "Actions" holds
          every entry found, on all pages.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>Click "New Own Use".</li>
          <li>
            Pick the "Branch" and, if the goods should come from one area only,
            the "Area" ("Whole branch" otherwise). Give the "Date", who "Issued
            By" and the "Reason", such as "Office pantry, November". Branch, Area and
            Date sit on one line; the help for "Area" is behind its green "i".
          </li>
          <li>
            Add the items with "Qty" and "Unit". "Free Here" shows what is free
            at the place, in red when it is less than the quantity. Items marked
            "Customer Provided" are not listed: they are not ours to use.
          </li>
          <li>
            "Expense Ledger" shows where the cost goes: the item's own "Expense
            Account" for the company (Masters › Items), else its item group's
            COGS/Expense Ledger. Pick another expense ledger on the line to
            charge it elsewhere, for example "Staff Welfare".
          </li>
          <li>
            Click "Save". The bins and batches are picked by the usual rule
            (earliest expiry first) and show in "Taken From (bin · batch)". A
            draft already counts as "Reserved" in the Stock Check.
          </li>
        </ol>
        <h3>Submit</h3>
        <p>
          Click "Submit" when the goods are taken. The entry gets its number
          (OU/...), the bins are picked again with the stock as it is then, and
          the goods leave at their FIFO cost. The books get Dr each line's
          Expense Ledger, Cr the item group's Stock Ledger. The "Ledger Posting"
          section shows this: on a draft at today's cost, once submitted what
          was posted. If stock is short or a line has no expense ledger, a popup
          lists each line with "Go to line"; if the item group's Stock Ledger is
          not set, the missing-ledgers popup offers "Set ledgers" or "Ask to
          set". The draft is kept either way.
        </p>
        <p>
          "Print ▾" gives the "Issue Slip": items, where they were taken from,
          the expense ledger and the cost.
        </p>
        <Note>
          "Cancel" sets a draft aside, or puts the goods of a submitted entry
          back into the bins they came from and reverses the ledger entries.
          Files go in "Attachments" at the right, also after Submit.
        </Note>
        <p>
          A submitted entry also shows "Stock Entries": each bin and batch the
          goods were taken from, with the quantity out and its cost (see Goods
          receipts, "Stock Entries").
        </p>
      </>
    ),
  },
  {
    id: "erpnext-entries",
    title: "ERPNext entries",
    summary:
      "Vouchers brought over from ERPNext, read only, posted with ERPNext's own ledger and stock lines.",
    body: (
      <>
        <p>
          The entries made in ERPNext before MyERP come across one month at a
          time, from an Excel file a month made from the ERPNext backup. Each
          ERPNext voucher (Purchase Invoice, Sales Invoice, Delivery Note, Stock
          Entry, Payment Entry, Journal Entry and the rest) becomes one "ERPNext
          Entry" with its ERPNext number, date, party, bill number and item
          lines. Its ledger lines and stock lines are ERPNext's own, values
          included, so the trial balance and the stock in MyERP match ERPNext to
          the rupee.
        </p>
        <h3>Bring a month across (Owner only)</h3>
        <ol>
          <li>
            Open "Admin", then "Migration Tools", and under "Entries since the
            books began" click "Import Months…" beside the company. "Next Month
            To Import" says which month comes next. The first month is the one
            the first file holds (ERPNext may begin after the books do, when
            earlier years came from Tally), never before "Books Beginning From";
            after it each month follows in turn.
          </li>
          <li>
            Once, click "Upload Name Map…" and choose an Excel file with a sheet
            "Warehouses" (the ERPNext warehouse in the first column, the MyERP
            store in a column headed "MyERP …", written as the branch, or
            "Branch › Place") and a sheet "Accounts" (the ERPNext account and
            the MyERP ledger). A warehouse or account whose name, without
            ERPNext's " - ABC" ending, is already a MyERP branch or ledger needs
            no line. Customers and suppliers are found through their own import.
          </li>
          <li>
            Choose the "Month File" and click "Check File". The check lists each
            ERPNext type with its count, and every line to fix with its sheet,
            row and ERPNext number: an item, party, ledger or store not found,
            an entry that does not balance, a date outside the month, stock that
            would go below zero. "Download Check Sheet" saves the list. When
            nothing is left to fix, click "Import" with the month's name.
          </li>
          <li>
            The bar shows the entries coming in. You can leave the page; the
            import carries on when you open it again. If an entry is refused (a
            closed month, say), it stops and shows why: fix the cause and click
            "Carry On".
          </li>
        </ol>
        <p>
          "Months Imported" lists each month with its entries and the check at
          the month end: "Trial Balance Difference ₹" (MyERP against ERPNext's
          trial balance, account by account), "Stock Value Difference ₹" and
          "Stock Qty Differences" (against ERPNext's stock balance, per store
          and batch). A green ✓ means it matches; "Open Check" shows the
          accounts and items that differ. "Remove This Month" (the latest month
          only) cancels its entries, newest first, so it can be imported again.
        </p>
        <p>
          To see them, open "Admin", then "Migration Tools", and under "Entries
          since the books began" click "See Entries" beside the company. The
          list shows "ERPNext Number", "ERPNext Type", "Date", "Party", "Bill
          No", "Grand Total ₹" and "Status"; the box at the top picks one
          ERPNext type, and each column has its own search. Double-click an
          entry to open it. Only people who may see the books see these entries.
        </p>
        <p>
          An open entry shows the "Entry" box, its "Items", "Ledger Posting (as
          in ERPNext)" (each ledger with its debit or credit) and "Stock Entries
          (as in ERPNext)" (each store and batch, with the quantity in or out
          and its value). "Close" goes back to the list and "Print" prints it.
          Files can be added in "Attachments".
        </p>
        <p>
          An ERPNext entry cannot be changed. Its lines count in the ledgers,
          the stock reports and the stock value like any other entry, and the
          ledgers, items and parties it uses are "in use". The only thing that
          takes it out again is removing the whole month it came in with, which
          marks it "Cancelled". The rules of the books still hold: a month that
          is closed, a posting that does not balance, or stock that would go
          below nil is refused.
        </p>
      </>
    ),
  },
  {
    id: "opening-stock",
    title: "Opening stock",
    summary:
      "The stock each store holds on the day the books begin: one line per batch per bin, each at its own rate. Owner only.",
    body: (
      <>
        <p>
          Opening Stock puts in the stock each store holds on the company's
          "Books Beginning From" date, before the first entry. Only an Owner
          sees it in the menu and can make, submit or cancel it. Open "Entry",
          then "Stock", then "Opening Stock". The list shows each entry with
          "Store", "Lines", "Notes", "Value ₹" and "Status".
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            Click "New Opening Stock" and pick the "Store". "As On" is the
            company's "Books Beginning From" date (shown behind its green "i")
            and cannot be changed. Make
            more than one entry for a store if you count it godown by godown.
          </li>
          <li>
            Add one line per item. Under it, "Put away into bins" takes one row
            per batch per bin, as on the Goods Receipt: "Bin", "Batch No",
            "Packages", "Package Type", "Qty per Package" and "Rate ₹" (per
            stock unit). "Qty" is Packages × Qty per Package and "Amount ₹" is
            Qty × Rate. Bags of another weight go on another row ("+ Add bin").
            The bags are a must: every bag gets its own number (PK-…) on Submit,
            so no bag sits in stock without being known. "Done" folds the rows
            to one line; "Edit bins" opens them again.
          </li>
          <li>
            "Batch No" lists the item's batches. Type a new number and pick 'New
            batch "…"' to add it; give its "Mfg Date" and "Expiry Date" (a blank
            Expiry Date is worked out from the item's best-before). The new
            batch joins Masters › Batches on Submit.
          </li>
          <li>
            The same batch can sit in several bins, each line with its own rate.
            Each batch in each bin keeps that rate: when it is issued later, it
            goes out at that rate, and only then at the oldest other rates of
            the item.
          </li>
          <li>
            A customer's own goods (items marked "Customer Provided") go in as
            quantity only, held for the item's customer, with no rate.
          </li>
          <li>"Save" keeps a draft; "Submit" puts the stock in its bins.</li>
        </ol>
        <p>
          After Submit the "Packages" box lists every bag with its number; tick
          some to print only those. "Print" then offers "Bag Labels (label
          printer, 100 × 50 mm)", "Bag Labels (small label printer, 38 × 25 mm)"
          and "Bag Labels (A4 sheet, 24 a page)", the same labels as the Goods
          Receipt.
        </p>
        <h3>From an Excel sheet</h3>
        <p>
          Pick the "Store", then under "Actions" click "Download Blank Sheet".
          Fill one row per batch per bin and bag weight: "Item No" (or "Item
          Name"), "Batch No", "Mfg Date", "Expiry Date" (only for a new batch),
          "Bin", "Packages", "Package Type" (Bag, Box, Carton and so on), "Qty
          per Package" and "Rate". Then "Actions", "Import Lines from Excel…"
          adds the rows to the form. Rows that cannot be read are listed with
          their row number and left out; fix them in the sheet and import just
          those. Nothing is saved until you press "Save". One entry takes at
          most 1,000 lines.
        </p>
        <h3>Check Against Opening Balances</h3>
        <p>
          Opening Stock makes no ledger entry: the stock ledgers (under
          Stock-in-Hand) already carry their opening balances on the ledger
          (Masters › Ledgers). The box "Check Against Opening Balances", on the
          entry and above the list, shows for each stock ledger its "Opening
          Balance in Books", the value of "This Entry", "All Opening Stock
          Entries" and the "Difference". Each item's stock ledger comes from its
          main item group (Masters › Item Groups). The company page shows the
          "Opening stock difference" too; before go-live it should read
          "Balanced".
        </p>
        <h3>Print and cancel</h3>
        <p>
          "Print" lists "Opening Stock Sheet", the three "Bag Labels" sizes and
          "Download PDF". "Cancel" (with a reason) sets a draft aside, or takes
          submitted stock out of the bins again and cancels its bag numbers;
          this is refused once any of it has been used. Count sheets can be kept
          in the "Attachments" box.
        </p>
        <p>
          A submitted entry also shows "Stock Entries": each batch and bin put
          in, with its quantity, rate and value.
        </p>
      </>
    ),
  },
  {
    id: "stock-adjustment",
    title: "Stock adjustment",
    summary:
      "Our own goods counted more (Gain) or less (Shortage) than the books show, put right in stock and in the books. Owner only.",
    body: (
      <>
        <p>
          A Stock Adjustment puts right our own goods when a count finds more or
          less than the books show: a physical count, a bag found or lost, a
          wrong entry. Only an Owner sees it in the menu and can make, submit or
          cancel it. Open "Entry", then "Stock", then "Stock Adjustment". The
          list shows each entry with "Date", "Store", "Reason", "Lines", "Net ₹"
          and "Status". Goods used inside the company go on "Own Use" instead,
          and the stock on the day the books begin on "Opening Stock".
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            Click "New Stock Adjustment", pick the "Store" and the "Date", and
            give the "Reason" (pick "Physical Count", "Found in Store",
            "Damaged" or "Wrong Entry Put Right", or type your own). "Notes" (across
            the full width under them) can say who counted and where.
          </li>
          <li>
            Add one line per item: "Item", "Gain / Short" and, for a gain of a
            new batch, "Rate ₹". The line looks like a Goods Receipt line: its
            bins fold into one row with a green ✓ or a red mark, and "Edit bins"
            opens them.
          </li>
          <li>
            "Gain" adds stock found, under "Put away into bins". Each row gives
            "Bin", "Batch No" (with "Mfg Date" and "Expiry Date" for a new one),
            "Packages", "Package Type" and "Qty per Package"; "Qty" is worked
            out. Bag numbers are a must, as on a Goods Receipt: bags of
            different weights go on separate rows. "In Books" shows what that
            bin holds of that batch on the date. To add stock as a new batch,
            type its number in "Batch No" and pick 'New batch "…"'; it joins
            Masters › Batches on Submit.
          </li>
          <li>
            "Shortage" takes out stock that is missing, under "Take from bins".
            Pick the "Bin" and "Batch No", then the bag ("PK-000414 · 25.000 Kg"
            shows what is left in it) and the "Qty" missing. A part of a bag may
            be missing; the row then says how much stays in it. It cannot take
            out more than the bag or the bin holds.
          </li>
          <li>
            "Rate ₹" fills itself and is greyed out: an existing batch takes its
            own cost (the rate it came in at), and an item without batches its
            latest cost in the store. Only a new batch takes a typed rate; it
            starts from the cost of the item's last batch. A shortage's exact
            cost is fixed on Submit, batch first, then the oldest stock.
          </li>
          <li>
            Customer Provided items cannot be adjusted here; their quantity is
            set on "Stock Receipt" and "Stock Delivery".
          </li>
          <li>
            "Save" keeps a draft; "Submit" moves the stock and posts the books.
            Goods found are offered to sales orders at once: an order waiting
            for stock gets its pick list, and a short open pick list chooses its
            bins again (see "Sales orders").
          </li>
        </ol>
        <h3>In the books</h3>
        <p>
          Gains less shortages are posted for each stock ledger (from the item's
          main item group, Masters › Item Groups) against the company's "Stock
          Adjustment" ledger (under Direct Expenses): a net gain is debited to
          the stock ledger and credited to "Stock Adjustment"; a net shortage
          the other way. The "Ledger Posting" box shows this before and after
          Submit, and "Stock Entries" each batch and bin moved, with its value.
        </p>
        <h3>Print and cancel</h3>
        <p>
          "Print" lists "Stock Adjustment Sheet", "Bag Labels (label printer,
          100 × 50 mm)", "Bag Labels (small label printer, 38 × 25 mm)", "Bag
          Labels (A4 sheet, 24 a page)", "Retention Sample Labels (label
          printer, 100 × 50 mm)", "Retention Sample Labels (small label printer,
          38 × 25 mm)", "Retention Sample Labels (A4 sheet, 24 per page)" and
          "Download PDF". The small labels here carry no supplier line. Gained
          bags get their numbers on Submit, and the "Packages" box lists them;
          tick some to reprint only their labels. Retention sample labels are
          for a new batch found: the same set-up box and label as on the Goods
          Receipt ("Samples Per Batch", "Sample Size", "Sampled On", "Retain
          Until"), with the entry number and reason in place of the supplier and
          GRN. "Cancel" (with a reason) sets a draft aside, or reverses the
          goods and the ledger entries of a submitted one: gained bags are
          cancelled and bags marked short get their quantity back. This is
          refused once gained goods have been used. Keep the signed count sheet
          in the "Attachments" box.
        </p>
      </>
    ),
  },
  {
    id: "manufacturing-orders",
    title: "Manufacturing orders",
    summary:
      "What to make, how much, by when and with which BOM version; its materials, Pack Details and batch sheet.",
    body: (
      <>
        <p>
          A Manufacturing Order says what to make, how much, by when and with
          which BOM version. Open "Entry", then "Production", then
          "Manufacturing Order" (the company needs the Production module). The
          list shows "MO No", "Item", "Qty", "BOM Version", "Batch No", "Due",
          "Waiting For" and "Status"; "Show" picks "Ready for Production",
          "Waiting for Inputs", "All Open (Ready and Waiting)", draft,
          completed, closed, cancelled or all orders. The order posts nothing in the books or the stock: the
          materials leave with a Material Issue (and what is not used comes back
          with a Material Return), both from "Create ▾" on the submitted order;
          the goods come in with a Production Entry, one each day, also from
          "Create ▾".
        </p>
        <h3>Ready for Production and Waiting for Inputs</h3>
        <p>
          The list opens on "Ready for Production": submitted orders (Not
          Started or In Process) with every material still to issue picked
          from stock, so these are the ones the floor can take up. An order
          with any material not fully picked shows under "Waiting for Inputs"
          instead, with "Waiting For" saying how many materials are short
          ("3 of 6 materials") and an amber "Waiting for Inputs" tag under its
          status. Material already issued counts as covered. Click a waiting
          order to see the "Waiting for Inputs" box at the right: each short
          material with "Needed", "Picked", "Short" and "Coming In" (the first
          purchase order, stock transfer or manufacturing order that will
          bring it, with its due date).
        </p>
        <p>
          Nobody needs to move an order by hand. When stock comes in at the
          branch (a Goods Receipt, a Stock Transfer received, a Stock
          Adjustment gain, Opening Stock, a Production Entry, a customer's
          Stock Receipt or a Material Return), the short materials of the
          waiting orders there are picked by themselves, earliest Due date
          first, keeping what each order already picked. Once nothing is
          short the order shows under "Ready for Production". A waiting order
          can still have what is picked issued with a Material Issue, so a
          part start is not blocked. The Manufacturing home page shows the
          "Waiting for Inputs" count with how many are ready for production.
        </p>
        <p>
          The list shows 25 orders a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          orders, not just this page: dates as they show (25-08-2026, 08-2026 or
          Aug), amounts with or without commas. Click a heading to sort by it,
          again to reverse. Print or Download PDF under "Actions" holds every
          entry found, on all pages.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>Click "New Manufacturing Order".</li>
          <li>
            Under "What to Make" pick the "Branch", the "Item" (only items with
            an active BOM are listed), the "Qty" and the "Unit". "BOM" (the BOM
            version) starts on the item's ★ default version; pick another active version
            if this batch should use it. A job work version shows "Job Work
            For", the customer named on its customer-provided items: only that
            customer's goods are counted for it.
          </li>
          <li>
            Give the "Start Date" and "Due Date", and if you like the "Sales
            Order" it is for, "Inputs From" (the area of the branch the materials
            come from), "Goods
            Go To", the "Supervisor" and "Notes".
          </li>
          <li>
            "Pack Details" are copied from the item ("MRP ₹", "USP",
            "Batch No", "Best Before") and from the BOM version
            ("Packing"). "Cleaning" (the pre-production cleaning) starts as the company's
            checks plus the BOM version's "Cleaning" notes, one per line. Change
            them here for this order; the item and the BOM stay as they are.
            "Pkd Date" starts as the Start Date. "Expiry Date" is worked out as
            the Pkd Date plus the Best Before, the day before the period ends
            (packed 24/11/2026, 18 months: 23/05/2028); type over it if it
            should be different.
          </li>
          <li>
            "Materials" lists what the BOM version needs for the quantity,
            marked "BOM": "Required" is the BOM's quantity for the order plus
            its "Loss %". These lines cannot be changed on the order: change the
            BOM, or use "Duplicate as new version". "+ Add material" adds an
            extra line, marked "Added": pick the material and its "Unit" and
            type the total to use for the whole order in "Required" (not per
            unit; "Per Unit" is worked out from it, and there is no "Loss %",
            so put any extra in the total). The total stays as typed if the
            order quantity changes. "Free Here" shows what is free in the
            branch after other orders, in red when short. A customer's goods can
            be added only on a job work order for that customer.
          </li>
          <li>
            Click "Save". From now on the order counts its materials as
            "Reserved" and what it makes as "Incoming" in the Stock Check. "Cost
            (Estimate)" at the right shows the materials at today's rates.
          </li>
        </ol>
        <h3>Submit and after</h3>
        <p>
          Click "Submit" when the order is final. It gets its number (MO/...)
          and the status "Not Started"; it becomes "In Process" once materials
          are issued and "Completed" when everything is made. A submitted order
          keeps everything except the "Start Date", the "Supervisor", the
          "Notes" and the added materials: those can still change until the
          order is completed or closed (an added material never below what was
          already issued). To change anything else, close the order and make a
          new one. Once an order uses a BOM version, that version's materials
          can no longer change.
        </p>
        <h3>Choose batches on the draft</h3>
        <p>
          While the order is a draft, the "▸" at the left of each material line
          opens "Free Stock By Batch": one row per bin and batch with its
          "Expiry", "Area › Bin", "Bags", what is free and "Take". Tick a batch
          to take all of its free quantity, or leave it unticked and type how
          much to take (whole bags are taken first, then part of the next).
          "Pick By Rule" fills it the way the rule would (earliest expiry
          first), "Untick All" clears it, and the tick in the heading takes
          every batch shown. Stock already held for another order or a pick
          list shows greyed, with who holds it under "Held For". The total
          under the rows shows what is chosen against what the order needs.
          "Chosen" on the material line shows the total. From "Save" the
          chosen bags are held for this order: no other order, pick list or
          Material Issue can take them. A smaller quantity trims the choice;
          cancelling the order lets them go. A material with nothing chosen is
          picked by the rule on Submit.
        </p>
        <h3>Pick the materials</h3>
        <p>
          The order is its own pick list. On Submit each material keeps the
          batches chosen on the draft; the others get their bins,
          batches and packages chosen by the same rule as a sales pick list:
          earliest expiry first, then oldest received; Quarantine and Rejected
          batches never; only from "Inputs From" (else the whole branch); a
          customer's goods only from that customer's stock. The "Pick Materials"
          box shows each material with what is "Still to Issue", what is
          "Picked" and "Picked From", with a green ✓ or a red ✕ and what is
          short. "Edit picks" opens one material with the "Area", "Bin", "Batch"
          and "Package" pickers (each offers only what is free) and the quantity
          in the stock unit; "+ Add package" adds a row and "Done" saves it.
          "Pick again" proposes a material afresh (or all of them, with "Pick
          again (all materials)"), for example once stock comes in. Picked stock
          is held for the order: other orders, pick lists, transfers and Own Use
          see it as not free until the order is cancelled or closed. A material
          added after Submit is picked when the order is saved.
        </p>
        <p>
          "Print ▾" gives the "Manufacturing Order (Batch Sheet)": what to make,
          the Pack Details, the materials and the expected by-products; and on a
          submitted order the "Material Pick List" for the store, sorted by bin,
          with a tick box per row and "Picked By" and "Checked By".
        </p>
        <p>
          "Production Order (Operator Copy)" is one A4 sheet to hand to the
          operators, with no rates or values: the order number as a barcode,
          what to make and by when, the Pack Details to print on the pack, "How
          To Pack" (what goes into one unit and how many units go into each
          bigger packing, from the item's units), the "Pre-Production Cleaning"
          checks with "Done", "By" and "Time" boxes, "Line cleared by" and "QC
          release to start", the BOM's Packing Notes as numbered steps with
          "Done" and "By" boxes, the "Materials To Collect" with how much is
          needed, how much was "Sent To Floor" by Material Issues (less
          returns), what is "Still To Send", the bins, batches and packages
          still to come from the pick list and the batches already sent, and a
          "Daily Output Log" and "Quality Checks" to fill in by hand. Under each
          batch of a certified (organic) material it prints the batch's
          Transaction Certificate, "TC … dt …", or "TC pending" when none has
          been entered yet (see "Transaction Certificates"). Each day's output is then entered in MyERP as a
          Production Entry.
        </p>
        <p>
          One order for many sales orders: when a submitted Sales Order is short
          of a product we make, MyERP first looks for a draft Manufacturing
          Order of the same product at the same branch (and the same customer,
          for job work). If there is one, the shortage is added to it and its
          materials are worked out again for the new total, instead of a new
          order being made; with two drafts, the oldest grows. The order's "For
          Sales Orders" box lists each sales order with the "Short Qty Added" (a
          sales order already covered by what the order makes reads "Covered").
          Cancelling a sales order, or "Remove" on a draft, takes its quantity
          back off; a draft left with nothing to make is deleted. Once the order
          is submitted its quantity is fixed and the next sales order starts a
          new draft. Orders can still be made by hand.
        </p>
        <Note>
          "Close MO" ends an open order made short: what is still to make is no
          longer planned and the rest of its materials stop being reserved.
          "Cancel" (with a reason) is allowed only while nothing has been
          issued. Files go in "Attachments" at the right, also after Submit.
        </Note>
      </>
    ),
  },
  {
    id: "material-issues",
    title: "Material issue",
    summary:
      "Materials sent to the shop floor for a manufacturing order, by scanning each package: checked against the pick list, at cost into Work in Progress.",
    body: (
      <>
        <p>
          A Material Issue sends materials out of the store to a submitted
          manufacturing order. On a long order make one each day or each trip:
          open the order and choose "Create ▾", then "Material Issue", as often
          as needed. "Entry", then "Production", then "Material Issue" lists
          them all with "Entry No", "Date", "Manufacturing Order", "Materials",
          "Issued To", "Value ₹" and "Status".
        </p>
        <p>
          Scan each package label in the "Scan Packages" box, or type its number
          (PK-000123, or just 123) and press Enter. The system checks the
          package against the order and fills in the item, bin, batch and
          quantity. A package goes out whole; type a smaller "Issue Qty" if only
          part of it is taken out. "Add All Picked" adds every package still on
          the order's pick list in one go.
        </p>
        <p>
          The "Check" column says "✓ On pick list" for a package the order
          holds, and "⚠ Extra" (amber) for a package of a material of the order
          that was not on its pick list: it is taken from free stock, so more
          can be issued a second time. A package is refused, with the reason in
          red, when it is not a material of the order, is held for another order
          or pick list, is not in the order's "Inputs From", or its batch is
          on hold. Issuing more than the order needs is not stopped: send back
          what is left with a Material Return.
        </p>
        <p>
          The "Details" box shows the "MO" (the Manufacturing Order, with the
          area its inputs come from), the "Issue Date" ("Return Date" on a
          return), "Issued To" ("Returned By") and "Notes". "Issued To" starts
          with the order's supervisor. The "Pick List Check"
          box at the right shows, for the whole order with this issue, each
          material's "Needed" and "Issued", with "✓", "+ over" or "to go".
          "Issues On This Order" lists the earlier ones.
        </p>
        <p>
          "Submit" gives the number (MI/…). Each package leaves its bin at its
          batch's own cost: Dr "Work in Progress", Cr each item group's stock
          ledger ("Ledger Posting" shows it before and after). A customer's
          goods (job work) are scanned the same way but move as quantity only.
          The order counts what is issued and becomes "In Process"; the issued
          packages leave its pick list. "Print" gives the "Material Issue Slip"
          with a sign line for the person it went to; under the batch of a
          certified (organic) material it prints "TC … dt …" or "TC pending". Only the Owner can cancel
          a submitted issue (a draft can be cancelled by whoever made it), and
          not after something of it has come back with a Material Return: cancel
          that first.
        </p>
      </>
    ),
  },
  {
    id: "material-returns",
    title: "Material return",
    summary:
      "Materials not used, back from the shop floor to the store at the cost they went out at.",
    body: (
      <>
        <p>
          A Material Return brings back what went out to a manufacturing order
          and was not used. Open the order and choose "Create ▾", then "Material
          Return". "Entry", then "Production", then "Material Return" lists them
          all.
        </p>
        <p>
          Scan each package coming back (or type its number and press Enter).
          Only a package that went out to this order and is not back yet is
          taken. Its "Went Out" quantity is filled in: if the bag was opened,
          type in "Coming Back" what is left in it. The package keeps its number
          and goes back to the bin shown in "Back To Bin" (the one it came from
          to start with; pick another if it goes elsewhere).
        </p>
        <p>
          Loose goods (issued without a package) are listed under "Loose Goods
          Out With The Order": "Bring Back" adds one, type the quantity and pick
          its "Package Type"; a new package is numbered on Submit and its label
          can be printed from it.
        </p>
        <p>
          "Submit" gives the number (MR/…). The goods come back at the cost they
          went out at (the average of this order's issues of that item and
          batch): Dr the stock ledger, Cr "Work in Progress". The order's
          "Issued" goes down by what came back. Only the Owner can cancel a
          submitted return, and not once a package it made has been used.
        </p>
      </>
    ),
  },
  {
    id: "production-plans",
    title: "Production plan",
    summary:
      "All the products of a project order in one plan: products at every BOM level, the materials they need against stock, shortages, and draft orders to make and buy.",
    body: (
      <>
        <p>
          A Production Plan works out a project order with many products, often
          sharing the same materials. "Entry", then "Production", then
          "Production Plan" lists the plans with "Plan No", "Plan Name", "Date",
          "Customer / Sales Order", "Products", "Branch" and "Needed By"; "New
          Production Plan" starts one.
        </p>
        <p>
          Give it a "Plan Name", "Plan Date" and "Branch". Under "Products In
          This Project" add each product with its "BOM Version" (the ★ version
          comes first), "Qty", "Unit" and "Due Date", or pick a "Sales Order"
          and press "Load Products" to bring in its products that have a BOM;
          the customer then comes from the sales order. On the "Free Stock" row leave "Use free stock of
          finished products first" ticked to make only what is not already in
          stock and free (in stock less held for other orders).
        </p>
        <p>
          After "Save" the plan shows "Products To Make (All Levels)": every
          product, including those inside other products through their own BOMs,
          with "Ordered", "Inside Others", "Free Stock" and "To Make".
          "Materials Required" adds up each material over the whole plan, in its
          stock unit: "Needed", "In Stock", "Held For Other Orders", "Free",
          "Coming In POs" and "Shortage", with what it is used in under its
          name. The plan holds no stock and posts nothing: it is worked out
          again from stock each time it is opened, and "Edit" changes it.
        </p>
        <p>
          "Create ▾", then "Draft Manufacturing Orders" makes one draft order
          for each product to make, inner products first; "Draft Purchase Orders
          For Shortages" makes draft purchase orders for the bought materials
          that are short, one per Preferred Supplier (materials without one are
          named and left out). Each can be done once; the orders appear under
          "Made From This Plan" and must be checked and submitted. "Print" gives
          the "Material Requirement" and the "Shortage List". A plan can be
          deleted until orders are made from it.
        </p>
      </>
    ),
  },
  {
    id: "production-entries",
    title: "Production entry",
    summary:
      "Finished goods made on a manufacturing order, one entry a day with its own batch; the last one closes the order with one cost per unit.",
    body: (
      <>
        <p>
          A Production Entry brings the goods made on a manufacturing order into
          the store. On a long order make one each day: open the order and
          choose "Create ▾", then "Production Entry". "Entry", then
          "Production", then "Production Entry" lists them all with "Entry No",
          "Date", "Manufacturing Order", "Batch No", "Made", "Made By", "Value
          ₹" and "Status".
        </p>
        <p>
          Each entry has its own "Batch No": the first takes the order's Batch
          No, later ones are offered the next number (DG-2612-14, then
          DG-2612-15); type over it if needed. "Made On" is the production date
          and "Pkd Date" starts as it
          and "Expiry Date" follows from the order's Best Before; MRP and USP
          stay the order's. Under "Goods Made" put the goods into bins as
          "Packages" × "Qty per Package" with their "Package Type"; each package
          gets its number (PK-…) on Submit, and "Print" gives "Package Labels"
          for them (100 × 50 mm, small 38 × 25 mm, or A4 sheets); on job work
          they name the customer. Making more than the order asked for is
          allowed (a gain).
        </p>
        <p>
          "Materials Used" is filled in by the system: the BOM quantity for what
          is made, loss included, at what each material cost the order (issued
          less returned). It shows "Issued", "Returned", "Used Before (BOM)",
          "Used Now (BOM)" and "Left On Floor". A material nothing of which was
          issued to the order stops Submit: issue it first. "By-Products and
          Scrap" from the BOM go into bins the same way, at the BOM's rate, and
          lower the cost. Submit posts Dr the goods' stock ledger (and each
          by-product's), Cr "Work in Progress". A customer's goods (job work)
          are counted as quantity only, so job work goods carry only our own
          materials' cost.
        </p>
        <p>
          On the last day tick "Complete The Order". "Order Closing" then shows
          each material's "Real Use" (what went out less what came back) against
          what the days took at BOM, with "Extra use" or "Gain", and gives the
          whole order ONE cost: the materials really used less all by-products,
          over everything made. Every batch of the order is brought to that cost
          per unit: what is still in stock is revalued, and what was already
          sold or used goes to the ledger that booked it. Send back anything
          left on the floor with a Material Return before this, as whatever is
          not returned counts as used. On Submit the order becomes "Completed"
          and its Work in Progress ends at nil.
        </p>
        <p>
          Only the Owner can cancel a submitted entry, and not once its packages
          have been used. Cancelling the entry that completed the order undoes
          the closing and opens the order again; an earlier entry of a completed
          order can only go after that one.
        </p>
      </>
    ),
  },
  {
    id: "purchase-orders",
    title: "Purchase orders",
    summary:
      "What the company asks a supplier for: drafts, submit and number, cancel. Nothing is posted to the books.",
    body: (
      <>
        <p>
          A purchase order says what you asked a supplier for, at what rate and
          by when. It is the first step of purchase: the goods receipt (GRN),
          the purchase invoice, the purchase return and the debit note follow
          from it. A purchase order posts nothing to the books or to stock.
        </p>
        <h3>Find the purchase orders</h3>
        <p>
          Click "Entry" in the top menu, point at "Purchase" and click "Purchase
          Order" in the list that opens to the right (on a phone, tap "Purchase"
          to open it). The orders are those of the company picked at the top
          right. "Entry" shows only when that company uses the Purchase module
          and your role may see purchase.
        </p>
        <p>
          The list runs across the whole screen. "Open (drafts and ordered)"
          shows first; pick "Drafts", "Received or closed", "Cancelled" or "All"
          in the box above the list. The list shows 25 orders a page, newest
          first, with "Showing 1–25 of …" and the page buttons under it. Every
          column has its own "Search" box above its heading, which looks through
          all the orders, not just this page: type in as many as you like, and
          only orders matching all of them stay. Dates can be typed as they show
          (25-08-2026, 08-2026 or Aug), amounts with or without commas, and
          "Draft" in "PO No" finds the drafts. "Clear searches" empties them.
          Click a heading to sort by it (▲ A to Z), again for Z to A (▼). The
          "Total" line adds up every order found, on all pages. Coming back to
          the list shows it at once and brings it up to date as you look. Click
          an order to see its details and activity at the right, with "Open" and
          "Print"; click it again to close the panel. "Edit" shows in that box
          only while the order can still be changed (a draft, or a submitted
          order with no goods receipt against it yet) and opens it for changes.
          Double-click an order or press Enter to open it. "Duplicate", in that
          box and on the order's own page, starts a new draft order copied from
          it (supplier, items and charges), dated today, with no number until
          it is submitted. Print and PDF of the list are under "Actions"; they
          hold every order found, not just the page shown.
        </p>
        <h3>Make a purchase order</h3>
        <ol>
          <li>Click "New purchase order".</li>
          <li>
            Under "Supplier and Dates" pick the "Supplier". If it is not there
            yet, type its name and click 'Create "…"': the "Add ledger" form
            opens in a new browser tab, under "Sundry Creditors" with the name
            filled in. Type its GSTIN and click "Fetch details": the name you
            typed is replaced by the name on the GST record. Fill in its credit
            terms and contacts and click "Save"; the tab closes and the order
            picks the new supplier with its credit term and contacts (only
            people who may add masters see this). The supplier's "Credit Term"
            and "Transporter" fill in by themselves; you can change them for
            this order. "Transporter" is "By Supplier" when the supplier sends
            the goods, or one of the company's transporters. Fill in the "Order
            Date", "Deliver To" (the branch the goods come to; the line under it
            says which store they go to) and "Due On" (the date the goods should
            be received by; an order cannot be saved or submitted without it),
            and if you like the "Quote Ref" (the supplier's quotation number).
          </li>
          <li>
            Under "Addresses", "Bill To" starts as the branch ticked as the
            default billing one (else the head office); pick another branch if
            the bill should name it. "Ship To" is the "Deliver To" branch. Pick
            the "Supplier Address" from the supplier's addresses (its default
            billing address to start with). Each shows as it will print: the
            street, "City - PIN", the state, then GSTIN, FSSAI, contact person,
            phone and email (from the branch, or from the company when the
            branch has none; FSSAI from "Licences and certificates" and from the
            supplier's documents). The supplier's address is kept on the order
            as it was, even if the supplier's addresses change later.
          </li>
          <li>
            For an overseas supplier an "Import Details" section appears. The
            order is in the "Currency" of the supplier's ledger (rates, totals
            and the print are in that currency, with no GST and no rupee value
            or exchange rate). Fill in the "Incoterms" and "Named Place", the
            "Mode" of shipment, "Loading Port" and "Discharge Port", "Origin"
            (country of origin), "Ship By" (latest shipment date), "Payment"
            method, "Partial" (partial shipment), "Transhipment" and "Insurance
            By", tick the "Documents" required and write the "Packing" and
            marking. The next
            order to the same supplier starts with these details (except the
            date).
          </li>
          <li>
            Under "Supplier Contacts and Agent", tick "Send Mail" for each
            person who should get the order by mail. The supplier's purchase
            contacts and its main contact are ticked to start with; a contact
            with no email cannot be ticked. The "Agent" starts as the
            supplier's "Purchaser" in this company (set on the supplier). Change
            it to a broker or firm from the suppliers list (marked "Supplier";
            add it as a supplier first) or to another person ticked "Purchaser"
            in "Masters" › "People & Transport" › "People" (marked "Purchaser";
            type a new name and pick 'Create "…"' to add one), or to "None";
            then tick who of them gets the mail. A purchaser is mailed at their
            own email, else the one they sign in with. Contacts themselves are
            added on the supplier's ledger. Tick "WhatsApp" for each person who
            should also get the order on WhatsApp; a contact with no phone
            number cannot be ticked. For now the ticks are only kept on the
            order: sending on WhatsApp comes later.
          </li>
          <li>
            Under "Items" pick an item in the empty row. Only items that may be
            bought from this supplier are offered (see the supplier's Products
            list). Type part of the item's name or its item no. to find it: the
            list shows the first 50 that match, so type more to narrow it. Under
            the item name the line shows its item no. and HSN, for example
            "IT-005579 · HSN 481910". The box under the item fills in with the
            item's "Purchase description"; change it for this order if you like
            (plain text, printed under the item name). Under it, "Batch No" is
            optional: type the supplier's batch or lot you want (for example a
            garden invoice number) and it prints under the item name as "Batch
            No HM/26/0412". The unit starts as the item's purchase unit. Type
            the "Qty". The "Rate" fills in from the supplier's own Item Prices,
            or else its "Buying" price list, and the line under it says which.
            Such a rate is locked: it shows grey with a 🔒, cannot be typed over
            and takes no "Disc %". To change it, change the price list or the
            supplier's "Item Prices". When the supplier has no price for the
            item, type the rate; the line says "Typed (no price set)", and you
            can add a "Disc %" if the supplier gives one. Opening a saved draft,
            "Duplicate", or changing the supplier or the date reads the prices
            again. A new empty row appears for the next item; "✕" removes a
            line.
          </li>
          <li>
            Under "Charges", click "+ Add charge" for an extra the supplier
            bills on the order, such as freight, packing or insurance. Each
            charge is a service item ticked "Use as Purchase Charge" in the
            Items master. Pick its "Basis": "Fixed" (type the "Amount"), "% of
            items" (a percent of the items' taxable value) or "Per unit" (a rate
            on the total quantity, only when every line is in the same unit).
            The "GST %" starts as the item's rate and can be changed; an import
            has no GST column. "Add to Stock Cost" says how the charge is spread
            into the cost of the goods: "By Quantity", "By Value", or "No" for
            an expense that is not part of stock cost. "Stock Cost per Item"
            below shows an estimate; the goods receipt works out the final cost.
            The "Totals" show "Items", "Charges" and the "Taxable Value".
          </li>
          <li>
            Under "Terms and Notes", "Terms Set" starts with the
            supplier's own set, else the company's default (see the chapter
            "Terms and conditions"); picking another set brings its text. The
            "Terms" box holds this order's own copy, printed on
            the order: change it here for this one order. Once you change the
            text by hand, picking another supplier keeps it. The "Note"
            is only for your own people.
          </li>
          <li>
            Click "Save" to keep it as a draft: the form stays open, so you can
            carry on adding and click "Save" again. A draft can be saved before
            it has any items. Click "Close" to leave it for later; open it again
            from the list ("Edit") to finish it. Click "Submit" to give the
            order its number and send it; an order needs at least one item to be
            submitted, and every line needs a rate. A line at rate 0 (for
            example on a draft a sales order made for an item with no supplier
            price) stops "Submit" with a popup naming the line, with "Go to
            line": put in the rate, or set the supplier's price and pick the
            item again. After "Submit" the page stays open on the submitted
            order, saying "Submitted as …" with the time; "Close" closes it.
          </li>
        </ol>
        <p>
          On the order's page, click an item's name to open the item itself
          (read only); "Close" there comes back to the order.
        </p>
        <p>
          The screen runs across the whole width. The boxes at the bottom show
          the "Totals" (taxable value, GST and the round off to the rupee), when
          payment falls due under the credit term ("Payment Due"; the exact
          dates are set on the purchase invoice) and the "Activity". GST comes
          from each item's rate on the order date. A supplier in the same state
          as the "Deliver To" branch charges CGST and SGST; one in another state
          charges IGST. An unregistered or composition supplier charges no GST,
          so its orders have none.
        </p>
        <h3>Print and PDF</h3>
        <p>
          Every entry screen has a "Print ▾" button with its other buttons; its
          list holds the print layouts ("Purchase order" for now; more layouts
          join this list). On the order, or on the entry form once the order is
          saved, "Print ▾" then "Purchase order" opens the order as the supplier
          gets it, in the print tab, with the print window: your letterhead, the
          "Supplier", "Bill To" and "Ship To" addresses, the dates, credit term
          and transporter, the items with their descriptions, the charges, a
          "Tax Summary" by HSN / SAC code, the totals, the amount in words, the
          terms and conditions and the signature. An import shows its shipment
          and payment terms, "Documents Required" and "Packing and Marking", in
          the order's currency with no GST. A draft prints with "DRAFT" across
          each page; a submitted order carries the signature of the person who
          submitted it (if one is saved under Users) and says "Document
          Generated By" who submitted it and when. "Our Contact" shows the
          person who made the order, with their mobile number. The supplier's
          box shows the people the order is mailed to, else its main contact.
          When the company has "Printing" ticked, the first page carries the
          small Lord Ganesha image at the top centre. "Download PDF" opens the
          same page: pick "Save as PDF" as the printer to keep a PDF. Safari,
          and any browser on an iPhone or iPad, always keeps its own page
          margins and prints the web address at the foot; there each page prints
          slightly smaller so the whole order still fits on one sheet. Pages
          after the first start with a short heading (logo, company, order
          number and date, the supplier "continued"); when the items run over, a
          page ends "Carried to page n" with the total so far and the next
          begins "Brought from page n-1". Every page has the order number and
          "Page n of m" at the foot.
        </p>
        <h3>Submit, change and cancel</h3>
        <ul>
          <li>
            "Submit" gives the order its number from the "Purchase order" series
            (see "Numbering") and makes it final: it can no longer be changed.
            Its date must fall in an open month of a fiscal year.
          </li>
          <li>
            A submitted order has a "Create ▾" button for the documents that
            follow from it. Goods kept in stock offer both "Goods Receipt" and
            "Purchase Invoice", whichever is still to do: the goods can come
            first or the supplier's bill can. "Goods Receipt" opens a new goods
            receipt for this order with its items filled in (see "Goods
            receipts"). After a receipt, "Purchase Invoice" opens a new purchase
            invoice with everything received and not yet billed (see "Purchase
            invoices"). Before any receipt, "Purchase Invoice" makes the bill
            from the order: its lines read "Goods To Come from Purchase Order
            …". Its "Submit" books the goods to "Bills Received but Goods not
            Received" and keeps their GST in "Input GST on Goods not Received"
            (GST credit is taken only once the goods arrive). The goods receipt
            made later brings the goods into stock at the bill's rate, clears
            that ledger and moves the GST to input GST; nothing more is billed
            for them. A bill can't be cancelled once its goods are received:
            cancel the receipt first. Bills before goods are for rupee orders
            only (an import's bill comes with its goods), and freight on such a
            bill is booked as an expense. When both kinds are pending the menu
            says "Purchase Invoice (goods received)" and "Purchase Invoice (from
            the order)". As goods are received the order's status becomes "Part
            received", then "Received".
          </li>
          <li>
            Services (design work, testing, repairs) and goods never kept in
            stock, such as printing cylinders, plates and punching dies (items
            with "Maintain stock" off), show "Bill Only" on the order. The item
            decides this; nothing is ticked on the order. They never go on a
            goods receipt: a Goods Receipt from an order with only such lines
            says "No items for receipt", and "Create ▾" has no "Goods Receipt".
            When the supplier's bill comes, use "Create ▾" › "Purchase Invoice":
            it makes a bill without goods receipt for what is still to be
            billed, each line marked "Bill Only from Purchase Order …", booked
            to the item's Expense Account. Fill in the bill number, date and
            total and "Submit": the order counts those lines as billed, and its
            status follows them like any other line ("Close Line" works on them
            too). If a draft of that bill exists the menu reads "Open Saved
            Draft: Purchase Invoice". Cancelling the bill puts the lines back to
            be billed. A Sales Order with goods never kept in stock puts them,
            in full, on the draft purchase order to the item's "Preferred
            Supplier" made on "Submit", and never orders them twice.
          </li>
          <li>
            A machine or other fixed asset is bought on the same order. In an
            item line, type the asset's name or "FA-" number: the picker offers
            the company's fixed assets after the items, and an Owner can add a
            new one with "Create fixed asset …" (the Fixed Assets screen opens
            in a new tab and the asset comes back to the order once saved).
            When nothing matches what is typed, the list ends with two lines:
            'Create "…"' makes a new item, 'Create fixed asset "…"' a new
            fixed asset. The
            line becomes a "Fixed Asset" line, shown after the item lines. Type
            the description for the supplier, the "HSN / SAC" (4 to 8 digits)
            and pick the unit and the GST rate, as an asset has no item master
            to bring them; an order in a foreign currency has no GST on it. The
            supplier's own costs for the same machine (packing, freight,
            erection) are more lines picking the same asset. Under an EPCG
            licence, pick "EPCG Licence · S.No" on the line: an Indian machine's
            bill takes it (type the "Duty Saved" there before "Submit"), and an
            imported machine's bill of entry, made from its import bill, starts
            with it. The order prints the lines like items, with their
            description and HSN; the FA number does not print. A fixed asset
            never goes on a goods receipt: "Create ▾" › "Purchase Invoice" makes
            the bill (the import bill for an order in a foreign currency), booked
            straight to the asset's group ledger. Part billing works, the
            "Fixed Assets Billed" box shows what is billed and pending, and
            "Close Line" and "Reopen Line" work there as in "Received".
          </li>
          <li>
            A submitted order shows a "Received" box: each stock line's
            "Ordered", "Received" and "Pending" quantity and its status
            ("Received", "… short", "… over", "Not received" or "Closed"). When
            the rest of a line will not come, click "Close Line", say why (for
            example "Supplier will not send balance") and click "Close Line"
            again: its pending quantity becomes 0 and the next goods receipt no
            longer offers it. When every line is received or closed the order's
            status becomes "Closed". "Reopen Line" undoes it. Closing and
            reopening are written to the order's Activity. A line on a draft
            goods receipt cannot be closed until that receipt is submitted or
            the line taken off it. Closing needs the right to submit purchase
            orders.
          </li>
          <li>
            "Email Supplier" on a submitted order opens one mail box. Pick the
            kind of mail under "Template": "Purchase Order" (the order itself),
            "Short / Excess Supply" (after a receipt that did not match) or
            "Reminder for Pending Supply" (while goods are still to come), or
            any other template made under Masters › "Mail templates". Only the
            templates that fit the order are offered. The template fills the
            subject and the words, which can still be changed before "Send", and
            the order's Activity names the template used. Each kind of mail
            works as below.
          </li>
          <li>
            "Short / Excess Supply" writes one mail to the supplier about every
            line that came short ("Short"), did not come ("Not received") or
            came in excess ("Excess"), all ticked; untick a line under "Lines"
            to leave it out. "To" starts with the contacts the order was mailed
            to and "CC" with you; type to add a supplier contact, a colleague or
            any address, and click "×" to take one off. The "Subject" follows
            the ticked lines ("Short and Excess Supply against PO No : …") and
            can be changed, as can the opening and closing words. The lines go
            in a grid. "Attach" adds the goods receipt as a PDF. "Send" sends it
            from the company's mail account (set under the company's "Mail
            Account"); replies come to you, and the order's Activity keeps a
            note of what was sent and to whom. Tick "Purchase order … (PDF)"
            under "Attach" to send the order with it too.
          </li>
          <li>
            "Reminder for Pending Supply", on an order that is "Ordered" or
            "Part received" (for example one opened from "Pending Purchase
            Orders" or the "Procurement Tracker") writes to the supplier asking
            when the quantity still to come will be supplied. The mail has a
            grid of every line still pending: "Item Code", "Item", "Ordered",
            "Received", "Pending" and "Expected Delivery" (in red, with the days
            late, once the date has passed). Lines received in full or closed
            are left out; untick a line under "Lines" to leave it out too. "To"
            starts with the contacts the order was mailed to, "CC" with you and
            the order's purchaser. The "Subject" ("Reminder: Pending Supply
            against PO No : …") and the opening and closing words can be
            changed, and "Attach" adds the order as a PDF. Under the lines a
            note shows when the last reminder went and how many have been sent.
            "Send" sends it from the company's mail account; replies come to you
            and each reminder is written to the order's Activity.
          </li>
          <li>
            The "Reminders" box on a submitted order lists every reminder sent,
            by hand or by the "Reminder schedule" (Masters), with when, how, the
            template, to whom and how many lines were pending, and says when the
            next automatic one is due. Tick "No Automatic Reminders" there to
            leave this order out.
          </li>
          <li>
            The "Purchase Order" template sends the order itself to the
            supplier, as a PDF in the printed layout. "To" starts with the
            contacts ticked "Mail" on the order (and the agent, if ticked), "CC"
            with you; add or remove people as in the other mails. The "Subject"
            reads "Purchase Order No : …" and the message can be changed. Click
            the file name beside "Attached" to see the PDF first. "Send" sends
            it from the company's mail account; replies come to you and the
            order's Activity notes it.
          </li>
          <li>
            Every order mailed with the "Purchase Order" template carries a
            "View and Accept Order" button: a private link made for that
            mailing, which the supplier opens without signing in (on a phone or
            a computer). It works for 90 days, and not once the order is
            cancelled. The supplier sees the order and its PDF, gives their
            name, and clicks "Accept Order" (with an expected dispatch date if
            they like) or "Report an Issue" with a comment; they can come back
            to the same link to add a comment. They can never change the order.
          </li>
          <li>
            Each reply comes to you, the Purchase team and the Owner as a notice
            under the bell ("Supplier accepted …", "Supplier issue on …"), which
            opens the order. The order's "Supplier Response" box lists each
            mailing (to whom, by whom, and when the link was opened) and each
            reply, and the orders list has a "Supplier Reply" column: "Not
            sent", "Sent", "Opened", "Accepted" or "Issue". An order that was
            never mailed and whose goods all came in the quantities ordered
            shows "Not required"; if anything came short or in excess it stays
            "Not sent", so mail the supplier about it.
          </li>
          <li>
            Until a Goods Receipt is made against it (even a draft one), a
            submitted order can still be changed: open it and click "Edit".
            Anyone who may submit purchase orders can do this. You can add or
            remove item lines and change quantities, rates (a rate locked 🔒
            from the supplier's own price or a price list stays locked),
            discounts, batch numbers, charges, "Expected Delivery", contacts,
            import details, terms and notes. "Supplier", "Order Date" and
            "Deliver To" stay as they were. Type the reason in "Why Is This
            Order Changed?" and click "Save Changes": the order keeps its
            number, the page shows "Changed on … by …", and Activity lists the
            reason with the old and new values. The printed order shows "Revised
            1 · date" under the number ("Revised 2" after the next change). If
            the order was mailed before, a note offers "Email Supplier" so the
            supplier gets the changed order; the "Supplier Response" box marks
            replies made before the change. Once goods are received, "Edit" goes
            away: use "Close Line" for quantity that will not come, or
            "Duplicate" for more. A draft Goods Receipt has to be deleted before
            the order can be changed.
          </li>
          <li>
            To replace an order completely (another supplier, say), open it,
            click "Cancel order", say why, and click "Cancel order" again; then
            click "Duplicate", change the copy and submit it. A cancelled order
            stays in the list with its reason.
          </li>
          <li>
            Once a submitted order names a supplier, item or unit, those count
            as "in use" and their key fields lock. A draft does not.
          </li>
        </ul>
        <h3>Attachments</h3>
        <p>
          Every entry screen has an "Attachments" box at the top of the column
          on the right of the page (below the form on a phone or a narrow
          window). Once the order is saved, drop files on it, or click "choose
          files" (or "take a photo" on a phone) to add the supplier's challan or
          invoice, the lorry receipt (LR), the e-way bill, photos and other
          papers: PDF, pictures, Word or Excel, up to 10 MB each. Each file
          shows as a button with its name and type; click one to see it right
          there beside the form, so you can check the paper against the entry as
          you read or type. PDFs and photos show in the page; Word, Excel and
          iPhone (HEIC) photos cannot, so use "Open in New Tab". Under the file
          are who added it and when, "Open in New Tab", "Remove" and its "Type"
          (pick another from the list to change it). Files stay with the order
          after Submit, and more can still be added later. Adding or removing a
          file is written to the order's Activity, which sits below in the same
          column. On a computer this column stays in view while you scroll the
          form, and scrolls by itself: with the mouse over the right side only
          the column moves, and with the mouse over the form only the form
          moves, so the paper stays beside the lines you are typing. Anyone who
          may make orders may add files; others, such as
          "Storekeeper", only see and open them. If the company has ticked this
          entry under "Attachment Needed to Submit" (Companies › "Attachments"),
          "Submit" is refused until at least one file is added; the draft is
          saved, so add the file and press "Submit" again.
        </p>
        <h3>Share With</h3>
        <p>
          Under "Attachments", every entry screen has a "Share With" box. Once
          the entry is saved, type a name under "Add Person" and pick the person
          (only people who may work in this company are listed). They get a bell
          notice ("… shared Purchase Order … with you", which opens the entry),
          and from then on the entry counts as theirs on their home page, as if
          they had made it: a shared order brings its receipts, pick lists,
          notes and bills with it. Each person shows with who shared it and
          when; "Remove" takes them off again. Anyone who may see the entry may
          share it, before or after Submit. Sharing only shows: it never lets a
          person change an entry their role may not. Adding or removing a person
          is written to the entry's Activity.
        </p>
        <p>
          The masters have the same box in their right-hand column, above "Tips"
          or "Activity": items, item groups, brands, units, batches, BOMs,
          credit terms, price lists, terms, mail templates, people, ledgers
          (customers and suppliers too), transporters, racks and bins, fixed
          assets, insurance policies and licences. Anyone who may see the
          masters may share one. An item, unit or other master used by every
          company is shared within the company picked at the top right. A
          customer shared with a person brings all its sales orders and bills
          onto their Sales home page, and a supplier its purchase orders onto
          their Purchase home page.
        </p>
        <h3>Connections</h3>
        <p>
          At the bottom of a saved order, "Connections" lists the goods
          receipts, purchase invoices, returns and debit notes made from it, and
          the sales order it was made for; click a number to open it. See the
          chapter "Connections".
        </p>
        <h3>Transit insurance</h3>
        <p>
          The "Transit Insurance" box says who insures the goods on the way.
          "Insured By" is "Us" when they travel under one of the company's
          marine policies (see the chapter "Insurance policies"), "Supplier"
          when the supplier insures them, or "Not insured". A new order starts
          with "Us" and the policy marked "Default For" purchases, when there is
          one valid on the order date. Under "Us", pick the "Policy"; the
          "Insured ₹" is the order total, plus 10% when the policy says so,
          worked out on "Save". A red line warns when the value is above the
          policy's "Limit per Transit" or above the cover left. Submitting the
          order uses up the policy's cover; the goods receipts and purchase
          invoices of the order show the same box, which cannot be changed
          there.
        </p>
        <h3>Advance licence on an import order</h3>
        <p>
          On an order to an overseas supplier, each item line has an "Advance
          Licence · S.No" picker under the item ("None, pay duty" when not under
          a licence). It fills in by itself with the licence line (licence
          number and S.No) that lists the item under "Our Items"; when the item
          is on two open licences, the one whose import window ends first is
          taken. Pick another line, or clear it to import that item paying duty.
          Different lines of one order may use different licences. The box
          "Advance Licences On This Order" shows, for each licence line used,
          the quantity and CIF value still left on the licence after this order
          and the other open orders; "Save" refuses a line that is past the
          licence's "Import Valid Till", in another currency, for an item not
          linked to that S.No, or above the balance.
        </p>
        <p>
          When the goods are shipped, "Print ▾" › "Licence Item List (for the
          customs agent)" asks for "To", "Supplier Invoice No · Date" and "Bill
          Of Lading", then prints a landscape page listing each item of the
          order against its licence number and S.No, so the agent files the bill
          of entry under the right licence lines.
        </p>
        <h3>Advances against the order</h3>
        <p>
          When the supplier is paid an advance for the order, a submitted
          order's "Create ▾" has "Advance Payment" (for people who make
          payments): it opens a new payment with the order filled in, at the
          share the order's credit term asks "with the order", or blank to
          type. The "Advances" box in the right column lists each payment made
          against the order, what its bills adjusted ("adjusted on …") and what
          is left, with "Advance Due", "Paid" and "Left To Adjust"; "Advance
          Paid" shows once the advance due is paid. The purchase invoice of the
          order's goods adjusts the advance when it is submitted. If the order
          is closed or cancelled, what is left becomes a plain "On Account"
          advance again.
        </p>
        <Note>
          Who may do what follows the role: "Purchase" may make, change and
          submit orders; cancelling needs an Owner or a role with "cancel" for
          purchase. People who may only look see "Open", never "Edit".
        </Note>
      </>
    ),
  },
  {
    id: "goods-receipts",
    title: "Goods receipts",
    summary:
      "What arrived against purchase orders, put away into bins and batches. Submit puts it into stock and the books.",
    body: (
      <>
        <p>
          A goods receipt (GRN) records the goods that came into one of your
          warehouses against a supplier's purchase orders: how much arrived, how
          much was rejected, and which bins and batches the rest went into. Open
          it from "Entry" in the top menu, then "Purchase", then "Goods
          Receipt", or from a purchase order's "Create ▾" button. The Purchase
          team and the stores (Storekeeper) can both make receipts. A submitted
          receipt's "Create ▾" button makes the "Purchase Invoice (supplier's
          bill)" or a "Purchase Return (goods sent back)". A receipt with goods
          sent back cannot be cancelled until the return is.
        </p>
        <p>
          The list shows 25 receipts a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          receipts, not just this page: dates as they show (25-08-2026, 08-2026
          or Aug), amounts with or without commas, "Draft" under "GRN No" for
          the drafts, and a number of days under "Days Waiting". Click a heading
          to sort by it, again to reverse. The "Total" line adds up every
          receipt found, on all pages, and Print or Download PDF under "Actions"
          holds them all.
        </p>
        <h3>Make a receipt</h3>
        <ol>
          <li>
            Click "New goods receipt". The form opens. Pick the "Supplier" (only
            suppliers with open orders are listed), the "Receipt Date" and the
            "Store" (the branch the goods came into).
          </li>
          <li>
            The supplier's open orders are listed under "Purchase Orders", each
            with the branch it was ordered for. Goods ordered for one branch may
            come into another, for example an order for "Head office" received
            at "Sankrail-1": the stock goes where it came in, and the "Purchase
            Invoice" is made at that branch. Only orders for branches in the
            same state as the "Store" are listed, because the
            supplier's bill and its GST follow the order's state; goods for a
            branch in another state are received there and then moved by a
            "Stock Transfer". Tick the orders the goods came against and click
            "Get items": each item still pending comes in with its pending
            quantity.
          </li>
          <li>
            Fill in the supplier's challan or invoice number and date ("Challan
            No" and "Challan Date"), the "Transporter", "LR No" (the LR or
            docket number), "Vehicle No", "E-way Bill No" and "Received By". For
            an overseas supplier also type the "Rate" (rupees per unit of the
            order's currency). Under "Quality Check" you may note the "Cartons"
            condition, whether the batch code is printed on the packs ("Batch
            Print") and who "Checked By"; the "Note" under "Notes" is only for
            your own people. "Received By" lists the people ticked "Stores" in
            "Masters" › "People & Transport" › "People", whether or not they
            sign in to MyERP; type a new name and pick 'Create "…"' to add
            someone.
          </li>
          <li>
            On each item, change "Received" to what actually came and put any
            damaged or short quantity in "Rejected". "Accepted" is the
            difference; only that goes into stock.
          </li>
          <li>
            Under the item, "Put away into bins" says where the accepted
            quantity went. Pick a "Bin" (or an area such as "AC Store") and, for
            a batch-tracked item, its "Batch No". Click "+ Add bin" to split it,
            for example 300 Kg in one bin and 300 Kg in another. The line says
            "600 of 600 Kg put away" once it all has a place.
          </li>
          <li>
            Each line's bins fold into one line under the item, for example "✓
            Bins: 600 of 600 Kg" with "2 bins · DC1028 · 15 bags × 40". Click
            "Edit bins" to open that line's bins, and "Done" to fold them again.
            Only one line is open at a time, so a receipt with many items stays
            short.
          </li>
          <li>
            The bins must add up to the "Accepted" quantity, each part needs its
            bin or area, and each bin of a batch-tracked item needs its "Batch
            No". Until then the line shows in red, for example "Bins: 264 of 304
            Kg · 40 Kg short". "Submit" then opens a box listing each such line
            with "Accepted", "In Bins" and "Difference"; "Go to line" takes you
            to it with its bins open. Nothing is submitted, and "Save" still
            keeps the draft. Fix the bin quantities (or the "Received" or
            "Rejected" quantity if that was wrong), then Submit again.
          </li>
          <li>
            A part receipt can be saved at any stage. Put away the lines you
            have done, leave the bin empty on the rest, and press "Save": the
            draft keeps every line, its quantities and batches. Come back later,
            pick the remaining bins, and Submit. A line without a bin shows "Bin
            missing" and stops only "Submit", never "Save".
          </li>
          <li>
            If the goods came in bags, boxes or drums, say so on each bin row:
            "Packages" (how many), "Package Type" ("Bag") and "Qty per Package".
            The quantity is then worked out: 5 bags of 20 Kg in bin B1 make 100
            Kg. Bags of another size, or in another bin, take a row of their own
            ("+ Add bin"), for example 1 bag of 10 Kg in bin B2; the line then
            says "110 of 110 Kg put away · 6 bags". The packing differs from one
            receipt to the next, so it is typed on each receipt. Leave
            "Packages" blank for loose goods.
          </li>
          <li>
            "Batch No" lists the item's batches. For a new batch, type its
            number and pick 'New batch "…"', then give its "Mfg Date" and
            "Expiry", one under the other in the "Mfg Date / Expiry" column
            (leave Expiry blank to have it worked out from the item's
            best-before). New batches are added to the Batches master on Submit.
            Batch numbers only need to be different within one item. When the
            order line has a "Batch No", the bins start with it: the item's
            batch of that number if there is one, else a new batch of that
            number. Change it if the goods came in another batch. The bins open
            inside their line, so the items table keeps its width; on a narrow
            screen only the bins box scrolls sideways.
          </li>
          <li>
            "Save" keeps a draft to finish later. "Submit" gives the receipt its
            number from the "Goods receipt (GRN)" series and posts it.
          </li>
        </ol>
        <h3>What Submit does</h3>
        <ul>
          <li>
            Puts the accepted goods into stock: one entry for each bin and
            batch, at the order's rate after discount, plus the order's charges
            marked "Add to Stock Cost" (spread by quantity or value). The
            receipt's "Charges" box shows each charge on its orders: "On the
            Order", how it was "Added to Stock Cost" ("By Quantity", "By Value"
            or "No (booked on the bill)") and what it added here ("Will Add" on
            a draft), with each line's share under it. Charges are not typed on
            the receipt: they come from the Purchase Order, and the supplier's
            bill settles them under "Charges on the Bill".
          </li>
          <li>
            Books the value: "Stock" (the item group's Stock Ledger) Dr, "Goods
            Received but Bills not Received" Cr. No GST is booked; that comes
            with the supplier's bill.
          </li>
          <li>
            Every item's main item group must have both its "Stock Ledger" and
            its "COGS/Expense Ledger" set for the company. If any are missing,
            Submit opens a box listing each such "Item Group", its "Items" (by
            line) and what is "Missing", all at once. If your role may change
            masters, "Set ledgers" opens that item group in a new tab at its
            "Accounts" box: pick the ledgers, save, and Submit again. If it may
            not, "Ask to set" sends a notice under the bell to everyone whose
            role may change masters, naming the item group, the missing ledgers
            and the receipt, with a link to the item group; the button then
            reads "Asked ✓". Nothing is submitted meanwhile, and the draft stays
            saved.
          </li>
          <li>
            Adds the accepted quantities to the orders, which become "Part
            received" or "Received".
          </li>
          <li>
            More than ordered may be accepted; the line turns amber with a
            warning. On Submit the Purchase team and the Owner get a
            notification (the bell at the top right) for each line that came
            over ("Over-receipt") or is still short ("Short receipt"), naming
            the order, item, quantities and who received it, and one ("Not
            received") listing the order's lines that did not come with it.
            Clicking a notification opens the purchase order with those lines
            marked, where a line can be closed; the order's Activity notes each
            one too.
          </li>
          <li>
            Gives every bag or box its own number, PK-000241 and on, from one
            series for all the companies of the group, so no two bags share a
            number and a bag keeps its number wherever it goes, shown in the
            receipt's "Packages" box with its item, batch, bin, the quantity
            received and left, and its status ("In stock"). The number is what
            the bag's sticker carries as a barcode, and the bags taken will be
            picked by it when stock is issued (to come). A cancelled receipt
            keeps its bags, marked "Cancelled".
          </li>
          <li>
            Makes a "Quality Inspection" for every new batch of an item ticked
            "Quality Check on Receipt": the batch starts as "Quarantine" and is
            not picked or issued until the inspection passes it (Entry › Quality
            › Quality Inspection). People with the Quality role and Owners get a
            bell notice. The receipt's "Quality Inspections" box lists them with
            their result, and the list's "Quality" column says "Waiting",
            "Passed", "Part Rejected" or "Failed". A receipt with a submitted
            inspection cannot be cancelled until an Owner cancels the
            inspection.
          </li>
        </ul>
        <h3>Receipt Checks</h3>
        <p>
          When the company has "Receipt Checks" (Admin › Quality Settings), the
          form shows them in a "Receipt Checks" box: answer each one while
          unloading ("Pass" or "Fail", a reading or a pick, with a "Note" if
          needed); a "Document" check passes once its file is in "Attachments".
          The "Result" column shows "Pass", "Fail" or "Not Done" as you answer.
          Submit needs every check answered; a failed check does not stop the
          receipt but stays on record and is shown on each inspection of its
          batches. A company without Receipt Checks keeps the older "Quality
          Check" box (carton condition, batch code print, "Checked By").
        </p>
        <h3>Ledger Posting</h3>
        <p>
          Once a receipt is saved, its "Ledger Posting" box shows the book
          entries: "Ledger", "Ledger Group", "Debit ₹" and "Credit ₹", with a
          total. On a draft it shows what Submit will post, worked out from the
          last "Save" (the strip says "Posts on Submit"); a ledger not set yet
          shows in red, for example "Stock Ledger of item group Tea not set".
          After Submit it shows the entries actually posted ("Posted"), and on a
          cancelled receipt it says they were reversed.
        </p>
        <h3>Stock Entries</h3>
        <p>
          Under "Ledger Posting", a submitted entry that moved stock shows its
          "Stock Entries" box: each line put into or taken out of the stock
          ledger, with "Item" (its name, then the item code and HSN), "Store /
          Bin", "Batch" (click it for Batch Trace), "In" or "Out", "Unit", "Rate
          ₹" and "Value ₹", and the totals. Goods coming in show their cost,
          with charges added to stock cost; goods going out show the cost they
          left stock at (FIFO), not the selling price. The value total matches
          the stock line of the "Ledger Posting". A customer's own goods show
          the quantity only ("Not our stock"). On a cancelled entry the strip
          says "Reversed on cancel". A draft has no stock entries yet: they
          appear once it is submitted.
        </p>
        <h3>Receipts entered late</h3>
        <p>
          A goods receipt (or any entry that brings stock in: opening stock, a
          stock adjustment gain, a transfer received) may be dated on any day of
          an open month, even before goods of the same item were issued. Oldest
          stock goes out first, so an issue made after the receipt's date that
          took newer stock is costed again: it now takes the late receipt's
          stock, and the difference in its cost is posted by a "Stock Re-cost"
          entry (RC/…) dated the issue's own date, between the stock ledger and
          the ledger that booked the issue ("Cost of Goods Sold" once invoiced,
          "Goods Delivered but Bills not Made" before, the Own Use ledger,
          "Stock Adjustment"; goods moved by a transfer carry it on to where
          they went). Both the receipt and the issue show it in a "Costed Again"
          box under "Stock Entries": "Re-cost", "Issue", "Receipt Entered Late",
          "Item", "Qty", "Cost Was ₹", "Cost Now ₹", "Difference ₹" and its
          "Ledger Posting". A batch item issues its own batch first, so a late
          receipt of another batch changes nothing. If the issue's month is
          locked, the receipt is refused until the month is opened. Cancelling
          the receipt puts the issues back as they were.
        </p>
        <h3>Postings on prints</h3>
        <p>
          Our own documents print their "Ledger Posting" and "Stock Entries"
          after the lines, as the screen shows them: the "Purchase Invoice" (its
          "Stock Entries" are those of the goods receipt that brought the goods,
          named under the box), the "Bill of Entry", the "Issue Slip" of Own
          Use, "Opening Stock" and "Stock Adjustment". A draft prints "Not yet
          posted: what Submit will post"; a cancelled entry prints "Cancelled:
          reversed". Documents that go to a supplier, customer or driver print
          without them: the "Tax Invoice", "Credit Note", "Delivery Challan" of
          a delivery note or a stock transfer, "Debit Note", "Return Challan"
          and the customer's "Receipt Slip" or "Delivery Challan". For our file,
          their "Print ▾" has "Office Copy (with postings)": the same document
          with "Office Copy · Postings", the "Ledger Posting" and "Stock
          Entries" right after its totals, on the same page when they fit.
        </p>
        <p>
          A submitted receipt shows "Submitted as … on … at …", its "Ledger
          Posting" and its "Activity". A submitted receipt cannot be changed:
          click "Cancel receipt" and say why. Cancelling reverses the stock and
          the book entries and shows the goods as pending on the orders again.
          It is refused if any of the goods have since been issued or moved,
          including by an entry dated later that needed them.
        </p>
        <h3>Challan Check</h3>
        <p>
          Once the supplier's challan is in "Attachments" (a PDF or photo, type
          "Supplier's challan", "Supplier's invoice" or "Other"), the "Challan
          Check" box at the top of the receipt reads it, the same way as the
          purchase invoice's "Bill Check", and compares it with what was
          received: "Supplier GSTIN", "Our GSTIN", "Challan No", "Challan Date",
          "E-way Bill No", "Vehicle No", and for each line the "HSN" and the
          "Quantity" (the challan's quantity against the quantity received). "On
          the Order" shows the order's quantity for reference. No rates or GST
          are checked here: the invoice's Bill Check does that. When the challan
          says more than was received, a red line at the top says so: if the
          goods never came, enter "Received" as on the challan and send the
          shortfall back with a Purchase Return, or ask the supplier to bill
          what was received. "Check Again" and "Mark as Seen…" work as on the
          invoice.
        </p>
        <p>
          On "Submit", a challan that differs opens "The supplier's challan does
          not match this receipt" with the differences: correct the receipt, or
          type why it is right and click "Submit with Reason" (kept in
          Activity). The Owner's choice under Admin › "Bill Reading" applies
          here too, and a challan from another supplier's GSTIN, or addressed to
          another company's GSTIN, is always refused.
        </p>
        <h3>Receipts waiting for the supplier's bill</h3>
        <p>
          In the list, pick "Bills Pending" in the picker at the top left. It
          shows the submitted receipts with goods the supplier has not billed
          yet. "Days Waiting" counts the days since the receipt date, in red
          after 30 days. "Bill Pending ₹" is the unbilled quantity at the
          receipt's stock rate, before GST, and "Billed" says "Not billed" or
          "Part billed". A bill that was saved but not submitted still leaves
          the goods waiting: "Billed" then reads "Draft bill" and the supplier's
          bill number, and clicking it (or "Open Saved Draft" at the right)
          opens that draft so you can check it and click "Submit". Goods sent
          back still count as pending, because the supplier bills what was
          received and a Debit Note settles the return. A line sent back whole
          and never billed waits for nothing. Click a receipt to see each item's
          "Accepted", "Billed" and "Pending" quantity at the right; "Make
          Purchase Invoice" there opens a new invoice filled with what is
          pending. A receipt leaves this list once everything on it is billed.
        </p>
        <h3>Printing the receipt, bin sheets and bag labels</h3>
        <p>
          "Print ▾" on a receipt lists its print layouts; each opens in a new
          tab and asks the printer straight away.
        </p>
        <ul>
          <li>
            "Goods Receipt Note": one A4 page with the supplier, order, challan
            and transporter, the "Items Received" (ordered, received, rejected,
            accepted, packages), the "Bin-wise Storage" (each bin with its item,
            batch, bags and bag numbers, such as "PK-000001 to PK-000005", one
            line for each bin row of the receipt, so "10 Bags of 250" and the
            "Loose" rest in the same bin print as two lines, just as on the
            screen), the quality check, and four places to sign. No rates or
            values are printed.
          </li>
          <li>
            "Office Copy (with postings)": the same note marked "Office Copy",
            with the "Ledger Posting" and "Stock Entries" (rates and values)
            for our file right after the goods, before the signatures. A
            draft says "Not yet posted".
          </li>
          <li>
            "Bin Sheets (A4)": one A4 page for each bin the receipt put goods
            into, to stick on or hang at the bin. The bin's name is printed
            large with its barcode and a QR code, then what this receipt put
            there and a list of its bags with a blank "Taken out (write in)"
            column.
          </li>
          <li>
            "Bag Labels (label printer, 100 × 50 mm)": one sticker per bag or
            box with the company, the bag number as text and as a barcode, the
            quantity, "Bag n of m", item, batch, expiry, the supplier's name,
            bin, date and receipt number.
          </li>
          <li>
            "Bag Labels (small label printer, 38 × 25 mm)": a small sticker for
            a small label printer, with the bag number as text and as a barcode,
            the quantity, the item name, item code, batch, expiry, "Bag n of m"
            and the supplier. Long names are cut short with "…". The company,
            bin and receipt number are left out; scanning the barcode still
            finds the bag.
          </li>
          <li>
            "Bag Labels (A4 sheet, 24 per page)": the same stickers, smaller, on
            A4 label sheets of 3 × 8.
          </li>
          <li>
            "Retention Sample Labels (label printer, 100 × 50 mm)", "Retention
            Sample Labels (small label printer, 38 × 25 mm)" and "Retention
            Sample Labels (A4 sheet, 24 per page)": labels for the samples kept
            back from each batch received. See below.
          </li>
        </ul>
        <h3>Retention sample labels</h3>
        <p>
          Once the receipt is submitted, choose "Print ▾", then one of the
          "Retention Sample Labels" layouts. Before anything prints, the page
          shows a "Retention Sample Labels" box:
        </p>
        <ul>
          <li>
            "Samples Per Batch": how many samples you keep of each batch (2 to
            start with). One label prints for each sample.
          </li>
          <li>
            "Sample Size": what each sample holds, such as "250 g". Printed on
            the label; it can be left empty.
          </li>
          <li>
            "Sampled On": the day the samples were taken, today to start with.
          </li>
          <li>
            A line for each item and batch on the receipt, with a tick box.
            Untick the batches you do not keep a sample of (lines with no batch
            start unticked). "Retain Until" is the batch's expiry date, or one
            year from "Sampled On" when the batch has none; change it on the
            line if your plan keeps samples longer.
          </li>
        </ul>
        <p>
          The labels show below the box as you change it. Press "Print Labels"
          (or "Close" to go back). Each 100 × 50 mm label reads "RETENTION
          SAMPLE" with the company and branch, such as "Apurvam Organics LLP
          (Sankrail-2)", "Sample n of m" and the sample size, the item and its
          code, the batch in large print, "Mfg / Exp", supplier, GRN and PO
          numbers, "Sampled" date with a "By" line to sign, and "Retain Until".
          Its QR code opens the batch in MyERP. The A4 sheet labels carry the
          same details, smaller and without the QR code. The small 38 × 25 mm
          label keeps "RETENTION SAMPLE" with "n of m", the QR code, item code,
          batch in large print, expiry, "Sampled" date, item name, supplier and
          "Retain Until"; pick paper size 38 × 25 mm in the print window.
          Nothing is saved: the labels can be printed again at any time.
        </p>
        <p>
          The bin sheets and bag labels come once the receipt is submitted,
          because the bags get their numbers then. To reprint only some stickers
          (a torn one, say), tick those bags in the "Packages" box and then
          choose a bag label layout: only the ticked bags print. "Download PDF"
          saves the receipt as a file.
        </p>
        <p>
          Scanning a bin sheet's QR code with a phone opens the "Bin contents"
          page (after signing in): the bin's name and branch, "In This Bin Now"
          (each item and batch with its quantity at that moment, after all later
          receipts and issues) and "Bags And Boxes Here" (the bags still in it).
          Scanning the barcode with a scanner gives the bin's code, such as
          "LOC-000003".
        </p>
        <h3>Attachments</h3>
        <p>
          Every entry screen has an "Attachments" box at the top of the column
          on the right of the page (below the form on a phone or a narrow
          window). Once the receipt is saved, drop files on it, or click "choose
          files" (or "take a photo" on a phone) to add the supplier's challan or
          invoice, the lorry receipt (LR), the e-way bill, photos and other
          papers: PDF, pictures, Word or Excel, up to 10 MB each. Each file
          shows as a button with its name and type; click one to see it right
          there beside the form, so you can check the paper against the entry as
          you read or type. PDFs and photos show in the page; Word, Excel and
          iPhone (HEIC) photos cannot, so use "Open in New Tab". Under the file
          are who added it and when, "Open in New Tab", "Remove" and its "Type"
          (pick another from the list to change it). Files stay with the receipt
          after Submit, and more can still be added later. Adding or removing a
          file is written to the receipt's Activity, which sits below in the
          same column. Anyone who may make receipts may add files; others only
          see and open them. If the company has ticked this entry under
          "Attachment Needed to Submit" (Companies › "Attachments"), "Submit" is
          refused until at least one file is added; the draft is saved, so add
          the file and press "Submit" again.
        </p>
        <Note>
          Receipts are made and submitted by the Purchase or Storekeeper roles;
          cancelling needs an Owner or a role with "cancel" for purchase or
          stock. The date must fall in an open month of a fiscal year.
        </Note>
      </>
    ),
  },
  {
    id: "purchase-invoices",
    title: "Purchase invoices",
    summary:
      "The supplier's bill, entered against goods receipts. Submit books it, with input GST and the due dates.",
    body: (
      <>
        <p>
          A purchase invoice is the supplier's bill. Open it from "Entry" in the
          top menu, then "Purchase", then "Purchase Invoice"; or from a
          submitted goods receipt's or purchase order's "Create ▾" button,
          "Purchase Invoice (supplier's bill)", which fills in what was received
          and not yet billed. "New purchase invoice" starts an empty one: pick
          the "Supplier" and click "Get items".
        </p>
        <p>
          The list of invoices shows 25 a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the invoices, not just this page: dates as they show (25-08-2026,
          08-2026 or Aug), amounts with or without commas, "Draft" under "PI
          No", and a receipt number, "Supplementary" or "No GRN" under "Goods
          Receipts". Click a heading to sort by it, again to reverse. The
          "Total" line adds up every invoice found, on all pages, and Print or
          Download PDF under "Actions" holds them all.
        </p>
        <p>
          The "Bill Type" at the top says what the bill is for. "Against goods
          receipts" is the usual bill for goods received into stock. "Without
          goods receipt" is for services and for goods not kept in stock (see
          "Bills without goods receipt" below). It is fixed once the bill is
          saved, and from then on shows greyed.
        </p>
        <ul>
          <li>
            "Supplier's Bill": the "Bill No" and "Bill Date" as printed on the
            supplier's bill, and the "Post Date" (posting date), which starts
            as the bill date. Change the posting date only when you book a bill
            on another day (a bill of 31 October entered on 2 November, say): it
            decides the month the entries and the GST credit go into. The
            "Credit Term" comes from the order; the due dates count from the
            supplier's invoice date.
          </li>
          <li>
            A supplier's bill number is entered only once in a financial year.
            "Save" and "Submit" refuse a "Bill No" that this
            supplier's bill already has on another purchase invoice, bill
            without goods receipt or supplementary bill of the same year,
            submitted or still a saved draft, however it is written (capitals
            and spaces do not count: "DTT/1201" and "dtt / 1201" are the same).
            The message names that entry, with an "Open" link to it. A cancelled
            bill does not count, so its number can be entered again; another
            supplier, or the same number in another financial year, is another
            bill.
          </li>
          <li>
            "Items" lists each receipt line still to bill ("To Bill"), at the
            order's rate. Change "Bill Qty", "Bill Rate" or "GST %" to match the
            bill; a line whose rate differs is shaded and says by how much. A 🔒
            beside the "Receipt Rate" means the order's rate came from the
            supplier's own price or price list. The "Bill Rate" stays open so
            the bill can be entered as the supplier made it, but when it is
            above that price a red note gives the difference, and on Submit the
            order's purchaser gets a bell notice and an email (from the
            company's Mail Account) asking for a rate-difference debit note
            ("Create ▾ › Debit Note" on the invoice). With no purchaser on the
            order, the notice goes to the Purchase team and Owners. "Remove"
            leaves a line for a later bill. Under each item name the line shows
            its item no. and HSN, here and on the submitted bill; debit notes,
            returns, delivery notes, sales invoices, credit notes and stock
            entries show them the same way. A batch-tracked item also shows
            "Batch" and the batch numbers its goods went into on the Goods
            Receipt; click a batch number to open its Batch Trace (see "Batch
            Trace").
          </li>
          <li>
            "Charges on the Bill" (freight, loading) come from the order. A
            charge ticked "Already in Stock Cost" was added to the goods by the
            receipt, so it only settles against it; an unticked one goes to the
            charge's own expense ledger. "Add charge" adds another.
          </li>
          <li>
            Type the bill's grand total in "Bill Total ₹". It shows "✓
            Matches our total", or our total and the difference. Submit is
            refused until they match; a difference under one rupee goes to Round
            Off. The same supplier invoice number cannot be entered twice for
            one supplier in a year.
          </li>
          <li>
            "Save" keeps a draft; "Entries on Submit" and "Due Dates" then show
            what Submit will post. "Submit" gives the invoice its number and
            posts it: the receipt's value comes out of "Goods Received but Bills
            not Received", GST goes to "Input CGST", "Input SGST" or "Input
            IGST" (made automatically under Duties &amp; Taxes), and the
            supplier is credited with the due dates. If the bill's rate differs
            from the receipt's (or charges are added to stock cost), the
            difference follows the goods to where they are now: stock still
            held, in any bin or branch, is revalued; goods already used take
            their share into the ledger that booked their use ("Cost of Goods
            Sold" once invoiced, "Goods Delivered but Bills not Made" before
            that, the Own Use ledger, "Stock Adjustment"). Goods sent back to
            the supplier take none: the Debit Note settles them. The "Where The
            Extra Cost Went" box lists each place, its entry, quantity, share
            and ledger. No stock moves: the receipt brought the goods in.
          </li>
          <li>
            An import bill: a goods receipt in a foreign currency (the order was
            in the supplier's currency, USD say) is billed on this same screen.
            "Bill Total", "Bill Rate" and the charges are typed in that
            currency, as printed on the supplier's bill. Three more boxes show
            under "Supplier's Bill": "Currency" (from the receipt, it cannot be
            changed), "Rate" (rupees per unit of that currency; it starts at the
            receipt's rate, change it if you book the bill at another rate) and
            "Bill ₹", which works itself out.
            The bill has no GST: import IGST and customs duty are paid on the
            bill of entry, which is a later entry. "Items" shows each line's
            amount in the currency and in rupees, and "Due Dates" show both.
            Submit credits the supplier with the rupee amount and clears the
            receipt's rupee value out of "Goods Received but Bills not
            Received"; when the bill's rate differs from the receipt's, the
            difference goes to the stock still on hand and "Purchase Price
            Difference", as for a rupee bill. The bill check is not run on an
            import bill.
          </li>
          <li>
            The list shows "Submitted", "Drafts", "Cancelled", "All" and "Goods
            received, not billed": the submitted receipts still waiting for a
            bill, each with "Make Invoice". A first due date already past shows
            in red.
          </li>
          <li>
            "Cancel invoice" asks why, reverses the entries and makes the goods
            "not billed" again. It is refused once stock it revalued has been
            used since. A billed goods receipt cannot be cancelled until its
            invoice is, and an invoice with a debit note against it cannot be
            cancelled until the debit note is.
          </li>
          <li>
            "Create ▾" on a submitted invoice makes a "Debit Note (goods sent
            back)" for goods returned on a Purchase Return and billed on this
            invoice, a "Debit Note (rate charged higher)" when the supplier
            agrees a lower price afterwards, or a "Supplementary Bill (rate
            charged lower)" when the supplier charges more afterwards. The
            invoice's "Later Changes" lists them, and it cannot be cancelled
            while they stand.
          </li>
          <li>
            <b>Bills without goods receipt.</b> Pick "Without goods receipt" as
            the "Bill Type". Under "Items and Services", each line picks an item
            (a service, or goods with "Maintain stock" off) or an expense
            ledger, such as "Courier Charges". An item brings its HSN or SAC
            code, unit and GST rate, and is booked to the "Expense Account" on
            its item master (shown in "Booked To"); a ledger is booked to
            itself, and you type its SAC code. A line can also pick a fixed
            asset (shown with "· fixed asset"): the machine itself, or its
            freight, erection, installation or any other cost. It is booked
            straight to the asset's "Asset Group" ledger, such as "Plant &amp;
            Machinery", also while the asset is being installed, and adds to the
            asset's cost; its GST is taken as input credit as usual. Make the
            asset first under Masters › Accounts › Fixed assets. Items kept in
            stock need a goods receipt first. An Indian machine bought under an
            EPCG licence picks its "EPCG Licence · S.No" under the fixed asset
            line, with the "Duty Saved ₹" from the invalidation letter (see
            "EPCG licences"); GST is charged as usual. "Add line" adds another.
            Submit debits each line's ledger and the input GST and credits the
            supplier, with the due dates. No stock moves. The list shows these
            bills with a "No GRN" tag.
          </li>
          <li>
            <b>An imported machine.</b> When the supplier's ledger is in a
            foreign currency (USD, say), the bill is in that currency: it is
            tagged "Import · USD", the lines take fixed assets only, "Rate" and
            "Amount" are typed in that currency, and you type the "Exchange
            Rate" (rupees per USD). There is no GST: import IGST and duty are
            paid on the bill of entry. Submit debits the asset's group at the
            rupee value and credits the supplier; the total is not rounded. Once
            submitted, "Create ▾", then "Bill of Entry (customs duty)", makes
            its bill of entry (see "Bills of entry").
          </li>
          <li>
            <b>Expense Against.</b> A bill without goods receipt for freight,
            loading, clearing, bagging or any other expense can be tracked
            against the purchase or sales bill it was spent for. In the "Expense
            Against" box, under "Items and Services", pick "Purchase Invoice" or
            "Sales Invoice" under "Against", then the bill under "Bill" (type
            its number or the party's name; only submitted bills are offered).
            One line takes the whole bill before GST by itself. To split one
            bill, such as a transporter's bill for two trucks, click "+ Add
            Another" and give each line its "Amount". The amounts may come to
            less than the bill, but not more. This is for tracking only: the
            entries, stock cost and GST do not change. On a submitted bill,
            click "Change" (or "+ Add") in the same box to add, change or remove
            these lines later; each change shows in Activity. The purchase or
            sales bill lists them in its "Connections" box under "Expenses
            Against It", and Reports › Purchase › Registers › "Expenses Against
            Bills" adds them up. The printed expense bill has an "Expense
            Against" table after "Ledger Posting", and a printed purchase bill
            an "Expenses Against This Bill" table with the total and its share
            of the bill. Both tables show the supplier's own invoice number
            ("Party Invoice No", "Supplier Invoice No").
          </li>
          <li>
            <b>Freight and CHA bills into stock cost.</b> A transporter's or
            clearing agent's bill can be added to the cost of the goods it was
            spent for. The charge item decides, never the bill: a service with
            "Purchase Charge" ticked and "Add to Stock Cost" set to "By Value"
            or "By Quantity" goes into the goods' cost; "No" goes to its expense
            account as before. On such a bill the box is called "Goods This Cost
            Is For" and is required: pick the submitted Purchase Invoice of the
            goods (an import bill too). One line takes all the stock-cost lines'
            value before GST; with several, give each its amount, adding up to
            it. Inside each goods bill the amount is shared over its goods by
            value or by quantity (the charge item's setting) and follows the
            goods to where they are now: stock still held is revalued, goods
            already used, sold or delivered take their share into the ledger
            that booked the use, shown in "Where The Extra Cost Went" after
            Submit. GST, TDS and reverse charge stay as usual. After Submit the
            goods named are locked: to change them, cancel the bill and enter it
            again. A goods bill cannot be cancelled while such a bill is on it,
            and goods billed before they came must be received first.
          </li>
          <li>
            <b>Reverse charge.</b> For some services the supplier's bill has no
            GST and we pay it to the government ourselves: goods transport
            (GTA), advocates' and legal fees, security services from a
            non-company, and any service bought from abroad. Set it once on the
            service item (Masters › Items, "Purchase" tab, "Reverse Charge")
            and, for a transporter that charges GST itself, tick "Charges GST On
            His Own Bill" on the supplier. A bill without goods receipt then
            sets "RCM" (reverse charge) to "Yes" by itself, with the reason
            under it. To change it, pick the other answer and fill in "Reason";
            the reason is shown on the bill and in Activity. Type the
            GST rate on each line as usual: the "GST We Pay ₹" column and the
            Totals line "GST We Pay To The Government" show the tax, while the
            "Bill Total ₹" is the bill without GST. "Input Credit" says
            whether that GST is taken back ("Can be claimed") or added to each
            line's ledger ("Cannot be claimed (add to cost)"); it starts from the
            items' "Not Eligible for GST Input" tick, and a line whose item has
            that tick adds its GST to its ledger either way. Submit credits
            the supplier without GST, debits the input GST and credits "Output
            CGST", "Output SGST" or "Output IGST (Reverse Charge)", kept apart
            from GST on sales because it is paid in cash. TDS works on the
            taxable value as before. The list shows an "RCM" tag, and the
            printed bill says "Reverse Charge: Yes" with the GST we pay.
          </li>
          <li>
            <b>Self Invoice.</b> When the supplier of a reverse charge bill has
            no GST registration (an advocate, say) or is abroad, the law asks us
            to make the tax invoice ourselves. "Submit" gives it the next number
            of the "Self invoice (reverse charge)" series (for example
            AOL/RCM/2627/00001; set its format in the company's document
            numbering like any other), dated the posting date. The bill shows
            "Self Invoice" with its number, and "Print ▾" › "Self Invoice"
            prints it: the supplier, our company as recipient, each line with
            its GST, the "Invoice Value", the tax we pay on reverse charge and
            what the supplier is paid. A Self Invoice is due within 30 days of
            the service, so when such a bill is still a draft 20 days after its
            bill date, the bell tells the Purchase people and whoever made it,
            once.
          </li>
          <li>
            A supplementary bill lists every line of the original bill at the
            quantity billed and kept. Type the "Revised Rate" on the lines whose
            price went up, the supplier's "Supplier Invoice No" and "Supplier
            Invoice Date", and the "Supplier's Bill Total". "Submit" credits the
            supplier with due dates from the original's credit term, counted
            from this bill's date, books the extra input GST, and adds the extra
            to the goods wherever they are now, as for an invoice ("Where The
            Extra Cost Went"). No quantity moves. It shows in the list with a
            "Supplementary" tag and is cancelled like any invoice.
          </li>
          <li>
            The "Attachments" box, at the top of the right-hand column, keeps
            the supplier's bill (PDF or photo) and any other papers, on the
            draft and after Submit. Click a file's name to see it beside the
            invoice, so the bill can be checked line by line without leaving the
            page. If the company has ticked this entry under "Attachment Needed
            to Submit" (Companies › "Attachments"), "Submit" is refused until at
            least one file is added; the draft is saved, so add the file and
            press "Submit" again.
          </li>
          <li>
            <b>Bill Check.</b> Once the supplier's bill is in "Attachments" (a
            PDF or photo, type "Supplier's invoice" or "Other"), the "Bill
            Check" box at the top of the invoice reads it and compares it with
            the entry: "Supplier GSTIN", "Our GSTIN", "Supplier Invoice No",
            "Supplier Invoice Date", and for each line the "HSN", "Quantity",
            "Rate" and "Taxable", then GST and the "Bill Total". It reads the
            e-invoice QR code first (exact, and it also shows the "IRN");
            without one, it reads the page itself (a computer-made PDF from its
            own text, a scan or photo by OCR). This is free and runs on MyERP's
            own server. Each row shows "✓ Same", the difference in red (for
            example "5 Pcs more on bill"), "Written differently" when the
            invoice number is the same but written another way (GST returns
            match on the exact number, so correct it), or "Not read" when that
            part could not be read clearly; "Not read" is never counted as a
            difference. When the supplier billed more than this entry has (a
            short receipt), a red line at the top says so. "Check Again" reads
            the bill afresh (after a better scan is added, for example); "Mark
            as Seen…" keeps a reason when the differences are known and
            accepted.
          </li>
          <li>
            On "Submit", a bill that differs opens "The supplier's bill does not
            match this entry" with the differences. Correct the entry, or type
            why it is right and click "Submit with Reason"; the reason is kept
            in Activity. If the Owner chose "Refuse Submit" under Admin › "Bill
            Reading", only an Owner can submit it as it is. A bill from another
            supplier's GSTIN is always refused: check the supplier or the file.
            A bill addressed to another company's GSTIN is refused too (the
            message names the company when it is one of yours). When the
            supplier made the e-invoice out to the wrong GSTIN and will not
            correct it, an Owner can type why and click "Submit Anyway"; the
            reason is kept in Activity and the red note stays on the Bill Check.
            Its input credit will show in the other company's GSTR-2B, so ask
            the supplier for a credit note and a fresh invoice.
          </li>
          <li>
            The Bill Check also looks up the invoice number it reads from the
            bill (from the QR code or the page). When that bill of this supplier
            is already entered on another purchase invoice, the box says "Wrong
            bill?" with "This bill may be entered twice", naming the other
            entry, and "Submit" is refused, for an Owner too: check whether the
            wrong file was attached or the bill was entered before.
          </li>
          <li>
            <b>TDS.</b> Every purchase bill (against goods receipts, without
            goods receipt, and supplementary bills) has a "TDS" box once it is
            saved. Each line gets a TDS section: from the "TDS Section" on its
            item or expense ledger; for goods, "194Q" when the company ticks
            "Deduct TDS on purchase of goods (194Q)"; otherwise none. On a draft
            you can change or clear a line's "Section" in the box; it is saved
            at once and kept when the bill is saved again. From 1 April 2026
            every section shows its payment code first, the number the challan
            and the TDS return use, then its Income-tax Act 2025 number and the
            old section: for example "1009 · 393(1) Sl. 2(ii) Rent: land,
            building, furniture, fittings (old 194I(b))" and "1024/1023 · 393(1)
            Sl. 6(i) Contractors …" (1024 for companies and firms, 1023 for
            individuals and HUF). Typing "1009" or "1024" in any "TDS Section"
            picker, or in an import file, finds the section. MyERP takes the
            section's rates and limits from the central "TDS Sections" list as
            on the bill's date and works TDS out on the amount before GST ("On ₹
            (Before GST)"): a bill whose lines in a section pass the one-bill
            limit deducts, and so does a bill that takes the supplier's year
            (this company, this financial year, shown as "Supplier's Year So
            Far") past the year limit, which then also catches up the earlier
            bills that did not deduct. The year goes by the supplier's PAN, not
            its name: when one supplier has two ledgers (say a Kolkata and an
            Assam GSTIN with the same PAN), the bills of both count together,
            and the box names the other ledger beside "Supplier's Year So Far".
            194Q deducts only on what passes ₹50,00,000. The rate follows the
            "Deductee Type" (from the supplier, else read from its PAN); a
            supplier without a PAN pays the higher "No PAN" rate. TDS is rounded
            to the rupee, and "Why" says how each line was worked out. On a bill
            dated 1 April 2026 or later a section shows its Income-tax Act 2025
            number first, with the old one in brackets, as "393(1) Sl. 6(i)
            (194C)"; an older bill keeps "194C". The section pickers show both
            numbers, so typing either finds it. A supplier abroad has no TDS
            here. Submit credits "TDS Payable 194C" (one ledger per section,
            made under Duties &amp; Taxes the first time) and credits the
            supplier with the bill total less TDS; the due dates split that net
            amount. Paying TDS to the government (challan), the 26Q return and
            Form 16A come in later pieces of work.
          </li>
          <li>
            <b>Lower TDS Certificates.</b> A supplier may get a certificate from
            the Income-tax department (section 197, now section 395; applied for
            on Form 13, now Form 128) to have TDS deducted at a lower rate, or
            none, by one of your companies. Enter it on the supplier's ledger,
            tab "GST and credit", box "Lower TDS Certificates": click "+ Add
            Certificate" and fill in "Company" (the company named on the
            certificate), "Certificate No.", "Section", "Rate %" (0 for a nil
            certificate), "Valid From", "Valid To" (within one financial year),
            "Amount Limit" (the amount before GST the lower rate covers) and
            "Notes", then click "Done". It is saved at once; attach the
            certificate's PDF in its "Attachments" box. Only an Owner can add,
            change or remove one. The supplier needs a PAN, and the certificate
            covers every supplier with that PAN. A bill dated from "Valid From"
            to "Valid To", under that section and for that company, takes the
            certificate's rate until its limit is used. The bill line where the
            limit runs out is split: the certificate's rate on the part still
            within the limit, and the normal rate on the rest; the TDS box shows
            both, and "Why" names the certificate. The box lists each
            certificate with its "Used" (on how many bills), "Left" and "Status"
            ("Valid", "Used Up", "Expired", "Not Yet Valid"). A debit note on
            such a bill gives that part of the limit back. Once a submitted bill
            has used a certificate, only its "Notes" can change and it cannot be
            removed; enter a revised certificate as a new line. The TDS Check
            works TDS out with the certificate too. A transporter who owns 10 or
            fewer goods carriages and has given the declaration with its PAN
            (section 194C(6)) has no TDS deducted at all: tick "Transporter
            Declaration" in the supplier's "TDS" box (it needs the PAN) and keep
            the declaration in its "Documents". Its bills' 194C lines then show
            "Transporter's declaration (10 or fewer goods carriages): no TDS.",
            the TDS Check agrees, and the TDS Register gives them reason "T".
            "Reports" › "Purchase" › "Lower TDS Certificates" lists them all,
            and the bell warns when one is nearly used up or about to end.
          </li>
          <li>
            "Print ▾" holds "Purchase Invoice" (or "Supplementary Bill") and
            "Download PDF", once the bill is saved. The print has the company's
            heading (and its image on the first page when "Printing" is ticked
            on the company), the "Supplier", "Bill To" and "Received At" boxes,
            the supplier's bill number and date, the posting date, the goods
            receipts and purchase orders, each line with its description, GRN
            and PO under the item and its quantity in the stock unit with the
            next unit up under it ("30 pkt" over "3 ctn"), the charges, the tax
            summary, the totals with "Less TDS" and "Net Payable", the "Ledger
            Posting", the "Stock Entries" of its goods receipt, the "Due Dates"
            and the signature. A draft prints with "DRAFT" across it. In the
            list, "Print" beside "Open" prints the selected bill. "Scan
            e-invoice QR", bills before the goods come and imports' bills come
            in later pieces of work.
          </li>
          <li>
            "Advance Against Order" shows, once the bill is saved, the advances
            paid against the purchase orders of its goods receipts (or of the
            order lines it bills straight from the order), each with what is
            "Left" of it. "Adjust Now ₹" starts at all that is left, up to what
            the bill leaves to pay after TDS, and can be lowered (0 means not
            now). Submit adjusts it: nothing more is posted, because the advance
            was debited to the supplier when it was paid, but the bill is
            settled by it, so Accounts Payable, Payment Due and Cash Outflow
            show only what is "Still To Pay". The print shows "Less advance"
            and "Still to pay" under the totals. A foreign currency advance is
            adjusted in its currency; the difference between its rate and the
            bill's goes to "Exchange Gain or Loss" with the bill. Cancelling the
            bill frees the advance again; or the Owner clicks "Cancel
            adjustment" under it on the submitted bill, which frees that
            advance and makes the bill due again by that much without posting
            anything (refused when payments already settle the bill, or when
            the adjustment posted an exchange difference: then cancel the
            bill). The box also says when the supplier
            has money "On Account" for no particular order: set that off from
            Accounts Payable.
          </li>
        </ul>
        <Note>
          Invoices are made and submitted by the Purchase role; cancelling needs
          an Owner or a role with "cancel" for purchase. The posting date must
          fall in an open month of a fiscal year.
        </Note>
        <p>
          A bill moves no stock itself: its "Stock Entries" box names the goods
          receipt that brought the goods in, with the quantity and value, as a
          link to it.
        </p>
      </>
    ),
  },
  {
    id: "purchase-returns",
    title: "Purchase returns",
    summary:
      "Goods sent back to the supplier against a goods receipt. Submit takes them out of stock.",
    body: (
      <>
        <p>
          A purchase return records goods sent back to the supplier, for example
          3 of 200 boxes that came damaged. Open it from "Entry" in the top
          menu, then "Purchase", then "Purchase Return"; or from a submitted
          goods receipt's "Create ▾" button, "Purchase Return (goods sent
          back)". The Purchase team and the stores can both make returns.
        </p>
        <p>
          The list shows 25 returns a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          returns, not just this page (under "Debit Note" type, for example,
          "Pending" or "Waiting"). Click a heading to sort by it, again to
          reverse. The "Total" line adds up every return found, on all pages,
          and Print or Download PDF under "Actions" holds them all.
        </p>
        <ul>
          <li>
            "Return Details": pick the "Receipt" (the goods receipt; the supplier
            comes from it), the "Return Date", the "Reason" ("Damaged in transit", "Short
            supplied", "Quality rejected", "Wrong item" or "Other"), and how the
            goods go back: "Transporter" ("By Supplier" when the supplier
            collects), "Vehicle No", "LR No" (the LR or docket number) and "E-way Bill".
            The "Note" under "Notes" is only for your own people.
          </li>
          <li>
            "Items Going Back" lists every line of the receipt, one row for each
            bin and batch it was put in, at 0. Type the "Return Qty". It cannot
            be more than was received less what went back before, nor more than
            is still in that bin. "Value ₹" is the quantity at the receipt's
            rate.
          </li>
          <li>
            Each row also shows the GST on the goods going back: "Bill Rate"
            (the rate on the supplier's bill, or the purchase order's rate after
            discount while the goods are not billed yet), "Taxable ₹", "GST %"
            and "GST ₹", with the Taxable, CGST and SGST (or IGST) and Total
            under the table. These are the figures for the e-way bill and what
            the Debit Note will take back. The return itself posts no GST; the
            Debit Note reverses the input GST.
          </li>
          <li>
            Where the bin holds bags that came in on this receipt, the row opens
            "Take from bins": "+ Add bag", pick the bag going back ("PK-000731 ·
            25.000 Kg" shows what is left in it) and the "Qty" from it; part of
            a bag may go back. Only this receipt's bags are offered, as goods go
            back to the supplier against their own bill; any other bag is
            refused. The row's "Return Qty" is the total of its bags. On Submit
            the bags are marked used (or part used), and "Cancel" puts them
            back.
          </li>
          <li>
            "Save" keeps a draft and shows "Entries on Submit". "Submit" gives
            the return its number, takes the goods out of the bin (from the
            receipt's own stock first) and moves their value out of "Goods
            Received but Bills not Received" and the item group's stock ledger.
            If the goods' cost has changed since they came in, the difference
            goes to "Purchase Price Difference". The supplier's account and GST
            are not touched: the Debit Note does that.
          </li>
          <li>
            A Purchase Invoice made from the receipt offers the full quantity
            received, returned goods included, because the supplier bills what
            was sent. Once the bill is in, "Create ▾" › "Debit Note" makes the
            debit note for the returned goods. If the bill leaves the returned
            goods out (it was made for 197, say), change the quantity on the
            invoice to match the bill: no debit note is needed then, and the
            receipt is settled when that bill is entered.
          </li>
          <li>
            To see which returns still need a debit note, pick "Debit Note
            Pending" in the "Show" box of the Purchase Return list. The "Debit
            Note" column says for each submitted return: "Pending" (the bill is
            in and no debit note made yet), "Part Done" (some debited, the rest
            still due), "Done" (with the debit note numbers), "Waiting for Bill"
            (the supplier's bill is not entered yet) or "Not Needed (Billed for
            Actual Qty Recd.)" (the bill left the returned goods out). Type in
            the search box above the heading to find, say, "pending". Click a
            pending return and "Make Debit Note" at the right opens the debit
            note for it.
          </li>
          <li>
            "Cancel return" asks why, puts the goods back into the bins they
            left and reverses the entries. It is refused while a debit note
            settles the return; cancel the debit note first.
          </li>
          <li>
            The "Attachments" box keeps photos of the damage, the return challan
            and other papers, on the draft and after Submit.
          </li>
          <li>
            "Print ▾" › "Return Challan" gives the challan to go with the goods:
            "Return To" (the supplier) and "Sent From" (our branch), the reason,
            the goods receipt, the supplier's challan, the purchase order and
            the transport, and the goods at the bill rate with their GST, an
            HSN-wise tax summary and the total, as the e-way bill needs. A note
            on it says the GST is adjusted by our debit note. "Download PDF"
            saves it. In the list, "Print" beside "Open" prints the selected
            return.
          </li>
        </ul>
        <Note>
          The return date cannot be before the receipt date and must fall in an
          open month of a fiscal year. Cancelling needs an Owner or a role with
          "cancel" for purchase or stock.
        </Note>
        <p>
          A submitted return also shows "Stock Entries": each bin and batch the
          goods left, with the quantity out and its cost.
        </p>
      </>
    ),
  },
  {
    id: "bills-of-entry",
    title: "Bills of entry",
    summary:
      "The customs bill of entry of an import: duty onto the cost of the goods, import IGST as input credit.",
    body: (
      <>
        <p>
          A bill of entry records the customs duty and IGST paid on imported
          goods. Make it from the import goods receipt: open the receipt and
          click "Create ▾", then "Bill of Entry (customs duty)". It is listed
          under "Entry", then "Purchase", then "Bill of Entry". Only a receipt
          in a foreign currency offers it.
        </p>
        <p>
          An imported fixed asset (a machine) has no goods receipt: make its
          bill of entry from its import bill in the same way ("Create ▾", then
          "Bill of Entry (customs duty)"). It is for home consumption only. Its
          duty (BCD, SWS, other) is debited to the asset's "Asset Group" ledger
          and added to the asset's cost; the IGST is input credit as for goods.
          The import bill cannot be cancelled while its bill of entry stands. A
          machine under an EPCG licence picks its "EPCG Licence · S.No" under
          the line: no duty is paid or posted, and the duty worked out is shown
          as saved and goes on the licence (see "EPCG licences").
        </p>
        <ul>
          <li>
            "Bill of Entry": type the "BE No", "BE Date" (bill of entry number
            and date) and "Port Code" (INCCU1 for Kolkata sea, say) as printed on it. The
            same number of the same port cannot be entered twice. "Type" is
            "Home Consumption" for goods cleared straight out, or "Into-Bond
            (Warehousing)" for goods kept in a customs bonded warehouse (see
            below). "Rate" is the customs exchange rate: the rupees per unit of the
            supplier's currency printed on the bill of entry; it is only used
            for the assessable value, not for the supplier's bill.
          </li>
          <li>
            "Paid By" (who paid the duty): "Us, by ICEGATE challan" credits "Customs Duty
            Payable" (made automatically under Duties &amp; Taxes) until the
            challan payment is entered; "Our CHA" asks for the CHA's ledger,
            which is credited instead, so the CHA's bill settles it. "Challan
            No" and "Paid On" are the ICEGATE challan the duty was
            paid by, from "Payment Details" on the bill of entry (for reference;
            leave them blank if you don't have them).
          </li>
          <li>
            "Items and Duties" lists each line of the receipt still to be
            cleared. "Unit Price" starts at the order's price: change it to the
            "Unit Price" printed on the bill of entry when the supplier invoiced
            another price, because customs work the value out from it, without
            rounding first (BE 6841648: 6.276918 × 2,346 × 85.35 =
            12,56,834.20). "BCD %" and "IGST %" are typed for each line from the
            bill of entry (type 0 when there is none): they vary by item, so
            they never fill in by themselves. "Assessable ₹" is the value plus
            freight, insurance and misc charges, times the customs rate, shared
            over the lines by value; correct it to the bill of entry if it
            differs. Copy them from the "Valuation" part of the bill of entry:
            "Freight %" or "Freight USD" as printed under "2.FREIGHT" (on FOB
            terms customs take 20% when the actual freight is not known),
            "Ins. %" or "Ins. USD" (insurance) under "3.INSURANCE" (1.125% when
            not known; a % is of the invoice value and misc charges), and "Misc
            USD" (misc charges) under "13.MISC CHARGE", which is added to the invoice
            value. Fill only one of the % and the amount. Each duty is worked
            out to 10 paise. As on the bill of entry, "Total Duty ₹" on each
            line and "Total Duty (paid to customs)" under "Totals" include IGST
            (BE 4354027: 3,272.70 + 327.30 + 6,538.80 = 10,138.80 per item); the
            total is rounded to the rupee, as on the bill of entry; the rounding
            goes with the duty into the goods' cost. Type "BCD %" and "IGST %";
            "BCD ₹", "SWS ₹" (10% of BCD) and "IGST ₹" (on Assessable + BCD +
            SWS + Other Duty) work themselves out. "Other Duty ₹" is
            anti-dumping, safeguard duty or cess. Type an amount to set it to
            the paise as assessed. Changing an amount or a rate works out the
            amounts after it again (a new BCD gives a new SWS and IGST), and a
            typed amount that is not what the rates give shows "Rates give …"
            under it. "Work Out" puts the duties back to the rates and keeps a
            typed "Assessable ₹".
          </li>
          <li>
            Part clearance: lower "Qty" (or "Remove" a line) and clear the rest
            on another bill of entry later. Together they never clear more than
            was received.
          </li>
          <li>
            "Submit" gives the entry its number and posts it on the bill of
            entry date: the customs duty (BCD + SWS + Other) goes onto the cost
            of the receipt's goods wherever they are now, and goods already used
            take their share into the ledger that booked their use ("Where The
            Extra Cost Went"); the IGST goes to "Input IGST"; "Customs Duty
            Payable" or the CHA is credited with the total. No stock moves.
            "Ledger Posting" shows the entries before and after.
          </li>
          <li>
            "Cancel bill of entry" asks why and reverses the entries; it is
            refused once the stock it added duty to has been used since. A goods
            receipt with a bill of entry cannot be cancelled until the bill of
            entry is. The bill of entry shows in the "Connections" of the
            receipt, its order and its purchase invoice, and "Print ▾" makes it
            as a PDF. Attach the bill of entry and the challan in "Attachments".
          </li>
        </ul>
        <h3>Goods under an advance licence</h3>
        <p>
          A line cleared duty free under an advance licence has an "Advance
          Licence · S.No" picker under the item. It comes from the purchase
          order line; pick another licence item, or "None, pay duty", if the
          bill of entry says otherwise. One bill of entry may clear different
          lines under different licences. Type "BCD %" and "IGST %" as on every
          line: the duty is worked out the same way but marked "saved, not
          paid", left out of the duty paid, and shown in "Totals" as "Duty
          Saved". Nothing is posted for those lines; a bill with every line
          under a licence posts nothing at all.
        </p>
        <p>
          "Advance Licences On This Bill" (after "Save") shows, for each licence
          item used, what was left before the bill, what this bill takes (the
          quantity in the licence's unit and the CIF value, which is the
          assessable value in the licence currency), what is left after, and the
          duty saved. "Submit" refuses a line whose licence is closed, whose
          "Import Valid Till" is before the bill of entry date, whose port of
          registration is another, or when the licence item has too little
          quantity or CIF value left. Cancelling the bill puts it back on the
          licence. An into-bond bill only notes the licence; each ex-bond bill
          takes its own quantity off it.
        </p>
        <h3>Goods kept in a bonded warehouse</h3>
        <p>
          Sometimes the goods go into a customs bonded warehouse and are taken
          out in smaller lots, each on its own ex-bond bill of entry.
        </p>
        <ul>
          <li>
            On the import goods receipt, put those goods in the place "In
            Customs Bond" (offered in "Bin" only on a receipt in a foreign
            currency). The goods are yours and show in stock reports, but they
            cannot be picked, issued, sold or moved until they are cleared.
          </li>
          <li>
            "Create ▾", then "Bill of Entry", on that receipt opens an
            "Into-Bond (Warehousing)" bill of entry. Type its number, date,
            port, "Bond Store" (the bonded warehouse's code and name) and
            "Rate", which fixes the assessable value of all the goods.
            "Bond Ends" (the end of the warehousing period) is one year from the bill of entry date
            unless you change it. Type the duty rates and amounts as customs
            assessed them in advance ("Inv. Gross Total" on the bill of entry):
            they show under "Duty Assessed in Advance" for reference only, are
            not rounded, and are not posted or paid on this bill; the list shows
            them as "(reference)" and leaves them out of its totals. It posts
            nothing. Its page shows "Still in Bond" and every ex-bond bill taken
            from it, and the list's "In Bond" view shows the ones with goods
            left. Thirty days before the period ends the purchase team and
            Owners get a bell notice if goods are still in bond.
          </li>
          <li>
            To take goods out, open the into-bond bill and click "Create ▾",
            then "Ex-Bond Bill of Entry". Type its number and date, "Qty to
            Clear" and "Move To" (the bin or area the goods go to), and the duty
            rates on that date. "Assessable ₹" is that quantity's share of the
            into-bond value; the bill that clears the last of it takes whatever
            is left, so the paise add up. "Paid By" works as above.
          </li>
          <li>
            Submitting an ex-bond bill moves the goods from "In Customs Bond"
            into the bin, same batch, at their cost plus the duty; the IGST goes
            to "Input IGST" in the month of the ex-bond bill. "Stock Entries"
            shows the move. Cancelling it puts the goods back into bond and
            takes the duty off, and is refused once they have been used. An
            into-bond bill cannot be cancelled while it has ex-bond bills.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "export-masters",
    title: "Export details in the masters",
    summary:
      "What an export needs filled once: ports, the customer's Export box, customs agents and forwarders, export descriptions, the bank's AD code, RoDTEP and RCMC.",
    body: (
      <>
        <p>
          Export documents (proforma invoice, export invoice, packing list, the
          customs agent's instructions and the bank's papers) print what is
          filled here once, so nobody types it again on each shipment.
        </p>
        <h3>Ports</h3>
        <p>
          Click "Masters" in the top menu, then "ImExp", then "Ports". MyERP
          keeps one list of sea ports, airports and inland container depots for
          everyone. Indian ports carry their customs code ("INCCU1 · Kolkata
          Sea"), others their UN/LOCODE ("DEHAM · Hamburg"). If a port is
          missing, click "Request Addition", pick the "List" "Port", type the
          code and the port's name and click "Send Request".
        </p>
        <h3>A customer abroad: the "Export" box</h3>
        <p>
          On a customer whose "GST type" is "Overseas", the "Details" part has
          an "Export" box under "Credit":
        </p>
        <Fields
          rows={[
            ["Currency", "The currency this buyer is billed in, e.g. USD."],
            ["Terms Of Delivery and Place", 'The Incoterm and its place, printed together as "CIF Hamburg".'],
            ["Advance % and Payment", 'How the buyer pays, e.g. 30% advance and the balance "D/P"; "Days" shows for D/A, a letter of credit or open account. The documents print it as "30% advance, balance D/P at sight".'],
            ["Port Of Discharge", 'Picked from the "Ports" list.'],
            ["Final Destination", "Where the goods end up, if not the port."],
            ["Notify Party", 'Who the shipping line tells on arrival: the customer\'s address ticked "Notify" under "Addresses" (only one; overseas customers only). None ticked prints "Same as consignee". An export order can pick another of its addresses.'],
            ["Consignee On Bill Of Lading", 'Blank for the buyer; for D/P or a letter of credit often "To Order of" the buyer\'s bank.'],
            ["Original Bills Of Lading", "How many originals the buyer wants (usually 3)."],
            ["Buyer's Bank and SWIFT", "Where our bank sends the documents for D/P or D/A."],
            ["Shipping Marks", "Printed on cartons and documents. {order} becomes the buyer's order number and {cartons} the carton numbers."],
            ["Documents The Buyer Needs", "Ticks for a certificate of origin, phytosanitary or health certificate and insurance certificate."],
            ["Declarations This Buyer Needs", 'Ticks for the declarations from "Export Declarations" that print for this buyer on every export invoice (see the next chapter).'],
          ]}
        />
        <p>The right-hand column shows the filled fields in an "Export" box.</p>
        <h3>Customs agents and forwarders</h3>
        <p>
          On a supplier, the "Exports" box has two ticks: "Customs Agent (CHA)"
          for the agent who files the shipping bills, and "Freight Forwarder"
          for the one who books the ship or flight. Only ticked suppliers are
          offered on export invoices.
        </p>
        <h3>Items, bank and company</h3>
        <p>
          On an item's "Sales" part, "Export Text" (export description) is the wording for
          customs, e.g. "Indian Black Tea (Assam CTC) in 2 g paper tubes"; left
          blank, the documents print the sales name. Carton weights and sizes
          come from the item's units, as before.
        </p>
        <p>
          On a bank ledger, "AD Code" is the authorised dealer code the bank
          gives for exports (7 or 14 digits). In the box
          "Correspondent Bank Abroad", "Bank", "SWIFT Code" and "Our Account
          There" name the bank abroad that receives foreign currency for this
          account, for buyers who pay by wire. "Bank Details" shows three boxes
          side by side: "Account" (Bank, Branch, IFSC, Account Number), "For
          Exports" (SWIFT Code, AD Code) and "Correspondent Bank Abroad".
        </p>
        <p>
          In the company's "Printing" box, tick "Claim RoDTEP On Exports" if the
          company claims RoDTEP. Under "Licences and Certificates", the kind
          "RCMC (export promotion council)" keeps the RCMC, e.g. from the Tea
          Board, next to the IEC and the LUT.
        </p>
      </>
    ),
  },
  {
    id: "export-declarations",
    title: "Export declarations",
    summary:
      "The manufacturer's and other declarations printed with export invoices: written once with blanks, printed by rule or for the buyers who ask.",
    body: (
      <>
        <p>
          Click "Masters" in the top menu, then "ImExp", then "Export
          Declarations". Each declaration is your own text, typed once, with
          blanks in curly brackets such as {"{invoice_no}"} or
          {" {country_of_destination}"}. When it prints for an invoice, every
          blank is filled from that invoice, its customer, its shipment box and
          the company. Click a blank under the "Text" box to put it in where the
          cursor is; a blank MyERP does not know is refused on "Save".
        </p>
        <Fields
          rows={[
            ["Name", "What the declaration is called, e.g. \"Manufacturer's Declaration\". No two may share a name."],
            ["Addressed To", '"Customs", "Buyer" or both; printed above the text.'],
            ["Print With", '"Every export invoice", "When the customer asks" (ticked on the customer), "When factory stuffed", "When a line is under a licence" or "For chosen countries".'],
            ["Countries", 'For "For chosen countries": one country a line, as the customer\'s country is written.'],
            ["Text", "The wording, with blanks."],
            ["Items Table", 'What the items table shows: none, or the invoice lines with HS code and quantity, with or without batches. Put {items_table} where it goes; without it the table follows the text.'],
            ["Signed By", "The person who prints it, or the name left blank to sign by hand."],
            ["Copies", "How many copies print (1 to 10)."],
          ]}
        />
        <p>
          A declaration no longer used is disabled, never deleted. On an
          overseas customer, the "Export" box has "Declarations This Buyer
          Needs": ticked ones print for that buyer even when their own rule
          would not. On an export invoice, "Print ▾" lists every
          declaration that applies, one page each with the company's
          letterhead and the signature.
        </p>
      </>
    ),
  },
  {
    id: "advance-licences",
    title: "Advance licences",
    summary:
      "Advance Licences (Advance Authorisation): what each licence lets you import duty free, the exports it asks for, and by when.",
    body: (
      <>
        <p>
          An advance licence from DGFT lets the company import set quantities
          and values free of customs duty (BCD, SWS and IGST), against a promise
          to export set quantities and values in time. Keep each licence under
          "Masters", then "ImExp", then "Advance Licences". Only an Owner can
          add or change one; everyone who sees purchases can look.
        </p>
        <ul>
          <li>
            "+ New Licence" opens the form. Type it in from the DGFT copy:
            "Licence No" (the 10 digits), "Licence Date", "Issued By", "File
            No", "Amendment" (the number of the last amendment sheet applied),
            "Port" (the port of registration, whose code bills of entry under it
            are filed at, such as INCCU1), "Norm Type" ("No Norms / Self Declaration", "SION"
            with its "SION No", or "Ad-hoc Norms"), "Currency", "Export Rate"
            and "Import Rate" (the licence's foreign exchange rates), "Bond /
            BG" (bond or bank guarantee) and "Duty Limit ₹" if the licence gives one.
            Once "Duty Saved ₹" is typed on the import lines, the limit is their
            total. "Imports Till" fills in 12 months from the licence date
            and "Export By" (the end of the export obligation) 18 months; change
            them if the licence says otherwise. A green "i" beside a name gives
            its full meaning.
          </li>
          <li>
            "Export Obligation" (it comes first, so its S.Nos are there to
            pick on the import lines): one line for each export item, with its
            "S.No" on the licence, the item as the licence names it, "HSN",
            "Qty", "Unit" and the FOB value in the licence currency and in
            rupees. Export invoices will count towards it once they are in
            Sales; until then "Exported So Far" stays at 0.
          </li>
          <li>
            "Imports Allowed": one block for each import item, with its "S.No"
            on the licence, the item as the licence names it, "HSN", "Qty",
            "Unit" and the CIF value in the licence currency and in rupees.
            Under it, in one row, "For Export S.No" names the export item it
            goes into (the licence's "Export Serial Number"), and "Duty Saved
            ₹" and "Duty Saved %" are copied from the licence. Below that,
            "Our Items" lists the items of ours it covers, one a line with its
            code, name and "Remove"; add more with "Add an item…". An item of
            ours goes under one S.No only. Bills of entry under the licence use
            these up, and "Used So Far" and "Balance" show what is left.
          </li>
          <li>
            "Norms": for each export item, the import items that go into it.
            Type "Net Per Export Unit" (how much one unit of the export takes)
            or "Wastage %" and the other is worked out from the licence
            quantities. "With Wastage", "For Full Export" (times the export
            quantity) and "On Licence" show side by side, with a green ✓ when
            they agree, or what is more or short. "Share Of CIF" is the line's
            part of the licence's total CIF. The summary on the right also shows
            "Value Addition": (FOB − CIF) ÷ CIF from the licence totals.
          </li>
          <li>
            "Bills Of Entry Under This Licence" lists each submitted bill of
            entry line taken off the licence: its numbers and port, the S.No,
            the quantity and CIF value taken and the duty saved. They move "Used
            So Far", "Balance" and "Duty Saved So Far".
          </li>
          <li>
            "Exports Under This Licence" lists each export sales invoice line
            counted on the licence once its shipping bill is typed (see "Sales
            invoices"): the invoice, shipping bill, customer, Export S.No, item,
            quantity in the licence's unit, and FOB in the licence currency and
            in rupees. They move "Exported So Far", "Export Done" and "Duty At
            Risk".
          </li>
          <li>
            "Export Orders Under This Licence" lists the submitted sales orders
            for overseas customers whose lines are under this licence (see
            "Sales orders"), with the Export S.No, item, quantity and what is
            still on order (less what has been shipped), and above it the total
            on order for each S.No.
          </li>
          <li>
            "Extensions and Closing": "+ Add Extension" records a DGFT letter
            that moves "Import Valid Till" or "Export Obligation Till": its
            "Date", "What" it moves, "DGFT Letter" and "New Date". The licence
            then works with the new date, and keeps the date as issued. When the
            exports are done, set "Status" to "Closing Applied" with the date
            the closing (EODC) was applied for ("Applied On"), and to "Closed"
            with the date ("Closed On") and number ("Letter No") of the closing
            letter. "Lapsed" is for a licence whose exports were not
            made in time. Attach the licence copy, the bond and DGFT letters in
            "Attachments".
          </li>
          <li>
            The list shows, for each licence, how much of the imports are used,
            how much of the exports are done, the two dates with the days left,
            "Duty Saved ₹" and "Duty At Risk ₹", and its status. An open licence
            shows "Imports Done" once its import date has passed or nothing is
            left to import, and "Export Done" once the exports are met. The
            picker above the list shows "Open" licences (with those whose
            imports or exports are done), or only "Imports Done", "Export Done",
            "Closing Applied", "Closed", "Lapsed", or "All". "Duty At Risk" is
            the duty saved for the share of exports still not made: what customs
            would ask back, with interest, if the exports were never made. It is
            shown only, never posted to the books.
          </li>
          <li>
            The Owners get a bell notice and a mail 90, 30 and 7 days before
            "Import Valid Till" and "Export Obligation Till" of an open licence.
            An extension that moves a date starts its reminders again.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "epcg-licences",
    title: "EPCG licences",
    summary:
      "EPCG licences: the machines each licence lets in duty free, the export obligation (6 times the duty saved) and its dates.",
    body: (
      <>
        <p>
          An EPCG licence (Export Promotion Capital Goods) lets the company
          bring in the machines on it free of customs duty, against a promise to
          export 6 times the duty saved within 6 years: half in years 1 to 4
          ("Block 1") and half in years 5 and 6 ("Block 2"), over and above the
          licence's "Annual Average" of exports, which must be kept each year
          first. Open "Masters", then "ImExp", then "EPCG Licences". Everyone
          who may see purchases sees the licences; only an Owner adds or changes
          one.
        </p>
        <ul>
          <li>
            The list has the four tiles "Open Licences", "Export Obligation",
            "Exports Still Due" and "Duty At Risk", and the "Show" picker:
            "Open" (with "Imports Done" and "Export Done", which show by
            themselves), "Closing Applied", "Closed", "Lapsed" and "All". Click
            a row to see its summary on the right; "Open" or a double click
            opens it.
          </li>
          <li>
            "+ New Licence" (Owners): type the "Licence No" (10 digits),
            "Licence Date", "Issued By", "File No", "Port" (of registration),
            "Customs" (the customs registration) and "Notification" (the customs
            notification) from the DGFT copy. "Imports Till" fills in at 24
            months, "Years" at 6 and "Ends On" at 6 years from the licence date;
            change them if the licence says otherwise. Type the "Average ₹"
            (the annual average exports to keep), the "FOB" on the licence and,
            under "Install At", where the machines are to be installed.
          </li>
          <li>
            "Capital Goods Allowed": each machine on the licence by its S.No,
            with its HSN, "Qty Allowed" and "Duty Saved On Licence ₹". Their
            total is the "Saved ₹" above.
          </li>
          <li>
            "Products That Count": each export product on the licence by its
            S.No, with its 8-digit HSN. Our items count for a product when their
            HSN is the same, all 8 digits; "Our Items" shows how many match.
          </li>
          <li>
            "Export Obligation" shows Block 1 and Block 2, what is counted so
            far and the time left; "Year By Year" shows each licensing year with
            the average to keep and what counts above it. Until a machine is
            bought under the licence the obligation is the licence's own figure;
            after that it follows the duty actually saved (6 times it, or 6 ×
            75% for an Indian machine). Exports count from the export sales
            invoices whose lines picked this licence, once their shipping bill
            is typed, in the year of the shipping bill: "Exports Against This
            Licence" lists each with its FOB ₹. Nothing is typed on this page.
          </li>
          <li>
            "Export Orders Under This Licence" lists the submitted sales orders
            for overseas customers whose lines picked this licence under "EPCG
            Licence" (see "Sales orders"), with the item, its HSN, quantity and
            order value.
          </li>
          <li>
            An imported machine comes in under the licence on its bill of entry:
            under the fixed asset line, pick "EPCG Licence · S.No" (empty is
            "None, pay duty"). Type the "BCD %" and "IGST %" as on the bill of
            entry: the duty is worked out and shown as saved, but not paid or
            posted. Submit is refused after "Import Valid Till", at another port
            than the licence's, for more than the S.No has left, or for a
            licence of another company. An Indian machine is bought under the
            licence on its purchase bill without goods receipt: under the fixed
            asset line pick "EPCG Licence · S.No" and type the "Duty Saved ₹"
            from the invalidation letter. GST is charged as usual; its
            obligation is 75% of the usual, 6 × 75% × the duty saved. Cancelling
            the bill of entry or bill puts it all back on the licence.
          </li>
          <li>
            "Machines Bought Under This Licence" fills in by itself from those
            submitted bills of entry and bills: each machine with its fixed
            asset, "Imported" or "Indian", the duty saved and the obligation it
            makes. A machine on a purchase order that picked the licence shows
            above them, marked "On Order", until its bill is submitted; it is a
            note only and counts for nothing yet. "Installation Certificate" has a row for each, due 6 months
            from its bill of entry or bill: an Owner types "Extended Till" (if
            DGFT extends it), "Certificate From", "Certificate Date" and "Sent
            To DGFT" and clicks "Save Certificates". The bell reminds the Owners
            30 and 7 days before a certificate is due while its date is blank.
          </li>
          <li>
            "Extensions and Closing": "+ Add Extension" records a DGFT letter
            that moves "Import Valid Till", the end of Block 1 or the end of the
            obligation. "Report On" is the date of the Block 1 online report after year 4.
            Set "Status" to "Closing Applied" (EODC, within 3 months of the end)
            or "Closed" with the letter. A licence is never deleted.
          </li>
          <li>
            "Duty At Risk" is the duty saved for the share of the obligation not
            yet met: what customs would ask back, with interest. It is shown,
            never posted. A bell notice and a mail go to the Owners 180, 90 and
            30 days before "Import Valid Till", the end of Block 1 and the end
            of the obligation.
          </li>
          <li>
            Add the licence copy, the bond and DGFT letters under "Attachments"
            once it is saved.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "supplier-complaints",
    title: "Supplier complaints",
    summary:
      "A complaint about a supplier's goods against their bill: mailed to them, followed up and kept for analysis.",
    body: (
      <>
        <p>
          A supplier complaint records a problem with goods we bought (damp tea,
          torn bags, short supply, a wrong item) against the supplier's bill,
          mails it to the supplier, and keeps their replies and how it was
          settled. It is listed under "Entry", then "Purchase", then "Supplier
          Complaints". Start one with "New" there, or from a submitted Purchase
          Invoice or a billed Goods Receipt: "Create ▾", then "Supplier
          Complaint". Nothing is posted to the books.
        </p>
        <ul>
          <li>
            "Complaint": pick the "Invoice" (our purchase invoice: type our bill number, the
            supplier's bill number or the supplier); the "Supplier" and the
            linked goods receipt and order come from it. "Type" (the complaint type) is
            typed in your own words, such as "Moisture / Musty Smell"; types
            used before are offered as you type, and the same words in other
            capitals count as the same type. Pick the "Priority", the "Action"
            wanted (Replacement, Debit Note, Take Back Goods, Rate Reduction or
            Explanation Only) and, if you want a reply by a date, "Reply By". Under
            "Details" type the "Description".
          </li>
          <li>
            "Items Complained About" lists the bill's lines: tick each one with
            a problem, type the "Affected Qty" (up to the billed qty), pick the
            "Batch" when the goods went into more than one, and say what was
            wrong under "Problem Found". "Value Affected" is the affected qty at
            the bill rate, before GST. A complaint about the bill as a whole
            (late delivery, papers not sent) needs no lines.
          </li>
          <li>
            "Description" says what was found and what you want done. Add photos
            of the damage, the lab report and the like in the "Attachments" box.
          </li>
          <li>
            "Save" keeps a draft that can be changed; "Delete Draft" on the view
            removes it.
          </li>
          <li>
            "Send to Supplier" opens the mail: "To" starts with the supplier's
            first contact with an email, "CC" with you. The complaint goes as a
            PDF, with the files ticked under "Attach", and the lines are listed
            in the mail. It is sent from the company's mail account and the
            complaint gets its number and shows "Sent". If it was raised another
            way (a call, WhatsApp), use "Mark as Sent" and say how. Once sent,
            the complaint itself cannot be changed.
          </li>
          <li>
            Every mail carries a "Reply to this Complaint" button: a private
            link for the supplier that works without signing in, for 90 days.
            They see the complaint, pick "We accept, will act", "We disagree" or
            "Need more details", write a message and may attach one file (their
            credit note or lab report). The reply lands in "Follow-up", the file
            in "Attachments", the complaint shows "Supplier Replied" and a bell
            notice goes to whoever sent it, the Purchase team and the Owner.
            Once the complaint is resolved or closed the link only shows it.
          </li>
          <li>
            When the complaint has a "Reply By" date, the first "Send to
            Supplier" has the tick "Send a reminder if no reply by …" (on by
            default). If there is still no reply on that date, a reminder goes
            once from 9 am to the same addresses, with a fresh reply link, and
            shows in "Follow-up" as automatic. The complaint shows "Automatic
            Reminder".
          </li>
          <li>
            "Follow-up" lists every step: when it was sent, reminders, the
            supplier's replies (in purple) and notes. "Send Reminder" mails it
            again; "Add Supplier Reply" records what they said (by mail or
            phone) and shows "Supplier Replied"; "Add Note" records anything
            else agreed.
          </li>
          <li>
            "Resolve…" ends it. "Replaced", "Debit Note Made", "Goods Returned"
            and "Rate Reduced" mark it "Resolved", with the "Recovered ₹"
            (picking the debit note fills its amount before GST) and the "Debit Note" or "Return" that settled it, and how it was "Settled". "Explanation Accepted", "Rejected by
            Supplier" and "Written Off" mark it "Closed", with nothing
            recovered. "Reopen" takes it back.
          </li>
          <li>
            The list shows open complaints first ("Open (Sent or Replied)");
            "Days Open" turns red once the reply date has passed. The bill, its
            goods receipt and the complaint link to each other under
            "Connections".
          </li>
          <li>
            Reports › Purchase › Supplier-wise › "Supplier Complaints" shows
            them by supplier, complaint type, item, item group or month. Sent
            complaints also lower the supplier's "Quality" in Supplier
            Performance, unless closed as "Explanation Accepted".
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "transaction-certificates",
    title: "Transaction Certificates",
    summary:
      "The certificate the seller's certification body issues for organic (certified) goods we bought, recorded against the bills and batches it covers.",
    body: (
      <>
        <p>
          For organic goods the seller's certification body issues a
          Transaction Certificate (TC) after the sale, with its own number and
          date. One certificate can cover several bills and several batches. It
          is entered under "Entry", then "Purchase", then "Transaction
          Certificates". Nothing is posted to the books, so a certificate can
          be added or corrected at any time.
        </p>
        <p>
          Which goods need one is decided by the item: an item ticked with a
          certification that has "Needs Transaction Certificate" ticked in
          "Masters", "Items & Stock", "Certifications" ("NPOP Organic", "EU
          Organic" and "NOP Organic" start ticked).
        </p>
        <h3>Enter a certificate</h3>
        <ol>
          <li>
            Click "New", or pick "Bills Waiting for TC" in "Show" and
            double-click the bill: the supplier, standard and bill are then
            filled in for you.
          </li>
          <li>
            Under "Certificate", give the "TC Number" and "TC Date" as printed,
            the "Standard" (for example NPOP Organic), the "Supplier" and the
            "Certification Body" that issued it. One supplier may use several
            bodies, so pick the one on this certificate; a new body can be added
            from the box with 'Create "…"', or in "Masters", "Items & Stock",
            "Certification Bodies".
          </li>
          <li>
            Under "Bills Covered", add each of the supplier's bills the
            certificate names ("Add a bill…"). Only submitted bills with an item
            ticked with the standard are offered.
          </li>
          <li>
            "Batches Covered" fills itself with the batches those bills' goods
            went into on their goods receipts, each at its billed qty. Untick a
            batch the certificate leaves out, or type a smaller "Qty On TC" (a
            certificate may give the net weight; the "Check" column then says
            how much less). More than billed is refused.
          </li>
          <li>
            Click "Save", then add the certificate's PDF in the "Attachments"
            box. The list shows "Not attached" until a copy is added.
          </li>
        </ol>
        <p>
          The same TC number of the same supplier cannot be entered twice. The
          view has "Edit" and "Delete"; deleting puts its bills back among the
          bills waiting.
        </p>
        <h3>Where it shows</h3>
        <ul>
          <li>
            On the batch's page in "Masters", "Batches": a "Transaction
            Certificates" box with the number, date, standard, body and qty.
          </li>
          <li>
            In "Batch Trace": under "Batch" for a bought batch, and in "Made
            From" for a batch we made, against each certified material it was
            made from ("TC pending" when one has not come yet).
          </li>
          <li>
            On the Manufacturing Order's Operator Copy and the Material Issue
            Slip, under each batch of a certified material: "TC … dt …", or "TC
            pending".
          </li>
          <li>
            In the "Connections" box of each purchase invoice it covers, under
            "Certificates".
          </li>
          <li>
            "Bills Waiting for TC" lists the submitted bills with items that
            need a certificate and no certificate yet, with "Days Waiting" (in
            red from 21 days).
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "debit-notes",
    title: "Debit notes",
    summary:
      "Goods sent back, debited against the supplier's bill at the bill's rate and GST.",
    body: (
      <>
        <p>
          A debit note takes off the supplier's bill the goods you sent back on
          a purchase return. For example: 200 boxes received, 3 damaged and
          returned, the supplier bills all 200: enter the bill for 200, then a
          debit note for the 3. Open it from "Entry" in the top menu, then
          "Purchase", then "Debit Note"; or from "Create ▾" on a submitted
          purchase invoice or purchase return.
        </p>
        <p>
          The list shows 25 debit notes a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the debit notes, not just this page. Click a heading to sort by
          it, again to reverse. The "Total" line adds up every note found, on
          all pages, and Print or Download PDF under "Actions" holds them all.
        </p>
        <p>
          When the bill deducted TDS, the debit note takes back TDS in
          proportion to what it debits: "TDS Payable" is debited for that share
          and the supplier's balance goes down by the note less it.
        </p>
        <p>
          With the "Reason" "Rate charged higher" a debit note instead takes a
          lower agreed price off goods already billed (no return needed). Make
          it from the invoice's "Create ▾" › "Debit Note (rate charged higher)".
          Every line of the bill is listed at the quantity billed and kept; type
          the "Agreed Rate" on the lines whose price came down (lower "Qty" if
          only part gets the new rate). "Submit" debits the supplier, reverses
          that much input GST and takes the difference off the goods wherever
          they are now: stock still held costs less, goods already used take
          their share off the ledger that booked their use ("Where The Extra
          Cost Went"). No quantity moves. A higher price needs a Supplementary
          Bill instead (see Purchase invoices).
        </p>
        <p>
          A cash discount the supplier allows on a bill takes the "Reason" "Cash
          discount" (or the invoice's "Create ▾" › "Debit Note (cash
          discount)"). Every line of the bill is listed at the quantity billed
          and kept; type the "Cash Discount %" once in "Cash Discount % on Every
          Line", or per line (lines left blank are not on the note). "Submit"
          debits the supplier, reverses the input GST on the discount and books
          the discount to "Discount Received" under Other Income. The cost of
          the goods does not change.
        </p>
        <p>
          A bill without goods receipt takes a debit note too, for goods not
          kept in stock such as printing cylinders, plates and dies (services
          take none). Use the bill's "Create ▾" › "Debit Note": the "Reason"
          reads "Bill without goods receipt" and "Items" lists each such line.
          Per line pick the "Claim": "Rate" and type the "Agreed Rate" (the
          difference on the "Qty" is debited), or "Sent Back" and the pieces
          returned (at the bill's rate; no bins, as they were never in stock).
          Lines left unchanged are not on the note, and a line can never be
          claimed beyond what was billed less earlier debit notes. "Submit"
          debits the supplier, credits the ledger the bill booked the line to
          (the item's Expense Account) and reverses that much input GST. A
          reverse charge bill can't take one yet. Goods kept in stock that were
          billed before they came take only "Not Received", for what never came
          ("Qty" up to what is billed and not received): it credits "Bills
          Received but Goods not Received" and the GST held in "Input GST on
          Goods not Received", and the order line no longer counts that quantity
          as billed, so it can be closed or billed again.
        </p>
        <p>
          With the "Reason" "Charges claimed back" a debit note takes back only
          the bill's charges, for example freight the supplier agreed to bear;
          no goods or return are needed. Make it from the invoice's "Create ▾" ›
          "Debit Note (charges claimed back)". The "Charges Claimed Back" box
          lists every charge on the bill: "On the Bill", "Claimed Before" (by
          earlier notes, including shares taken back on goods-returned notes)
          and "Claim Now", filled in at what is still unclaimed. Type a smaller
          amount to claim part of it, or "Remove" a line; a charge can never be
          claimed for more than is left. GST % comes from the bill. "Submit"
          debits the supplier and reverses that much input GST. "How It Comes
          Off" says where the charge goes: freight the goods receipt added to
          the goods' cost ("From the goods' stock cost") is taken off the cost
          of those goods wherever they are now, and the share for goods already
          used or sold comes off the ledger that booked their use; any other
          charge ("From the charge's expense") is credited back to its own
          expense ledger. No quantity moves. "Cancel debit note" puts the stock
          cost back and the charge can be claimed again.
        </p>
        <ul>
          <li>
            "Debit Note Details": "Invoice" is the supplier's bill (the supplier
            comes from it), the "Note Date", the "Reason" ("Goods returned")
            and, if the supplier sends its own credit note, its number and date
            in "CN No" and "CN Date".
          </li>
          <li>
            "Items" lists each returned line billed on that invoice and not yet
            debited ("Returned, Not Debited"). "Qty" starts at all of it; it can
            be lowered, not raised. Rate and GST come from the bill.
          </li>
          <li>
            "Totals" works out GST line by line and rounds the total to the
            rupee.
          </li>
          <li>
            "Save" keeps a draft and shows "Entries on Submit" and "Bill Due
            After This Note". "Submit" gives the note its number and posts it:
            the supplier is debited (what we owe on that bill goes down), "Goods
            Received but Bills not Received" is cleared for the returned goods,
            and "Input CGST", "Input SGST" or "Input IGST" is reversed. If the
            bill's rate differs from the receipt's, the difference goes to
            "Purchase Price Difference". No stock moves: the return already took
            the goods out.
          </li>
          <li>
            "Bill Due After This Note" shows the bill's due dates less its debit
            notes, taken off the latest due date first.
          </li>
          <li>
            "Cancel debit note" asks why and reverses the entries; the returned
            goods show as not debited again.
          </li>
          <li>
            "Charges": a note for goods sent back fills in each charge on the
            bill with its share for those goods. Freight the goods receipt added
            to the stock cost takes the share the receipt gave those goods, so
            it clears with them and nothing goes to "Purchase Price Difference";
            other charges are shared by value. Change an amount, "Remove" a
            line, or "Add charge" (for example return freight we paid, which is
            credited back to that charge's expense ledger). GST is worked out on
            the charges too. A "Rate charged higher" or "Cash discount" note has no charges; a
            "Charges claimed back" note has its own "Charges Claimed Back" box
            (see above).
          </li>
          <li>
            The "Attachments" box keeps the supplier's credit note and other
            papers. "Print ▾" › "Debit Note" gives the note to send to the
            supplier: the "Supplier" and "Issued By" boxes, the reason, their
            bill, our purchase invoice and return, the lines (a rate note shows
            the old and new rate under the item), the tax summary and the total.
            It has no ledger posting, which is ours. When the company has a
            "Bank Account for Payment" or UPI ID, the note ends with our
            "Payment Details" and a QR code for the supplier to pay us back.
            "Download PDF" saves it; in the list, "Print" beside "Open" prints
            the selected note.
          </li>
        </ul>
        <Note>
          Debit notes are made and submitted by the Purchase role. The date must
          fall in an open month of a fiscal year.
        </Note>
      </>
    ),
  },
  {
    id: "payments",
    title: "Payments to suppliers",
    summary:
      "Pay a supplier from a bank or cash ledger against its open bills, part or full, with a Payment Advice for the supplier.",
    body: (
      <>
        <p>
          A Payment is money paid to one supplier. Open it from "Entry" in the
          top menu, then "Accounts", then "Payment" (the list), and click "New
          Payment"; or tick bills on Accounts Payable and click "Make Payment".
        </p>
        <ul>
          <li>
            "Date", "Paid From" (bank and cash ledgers only, with the balance
            today), "Mode" (NEFT, RTGS, IMPS, UPI, Cheque or Cash) and
            "Supplier" are needed. "Pay To" picks one of the supplier's
            bank accounts (its Main one to start); it is needed to Submit a
            NEFT, RTGS or IMPS payment, as the bank file pays to it. "UTR" (or
            "Cheque No" and "Cheque Date") is not needed to Submit: fill it in
            once the bank has paid.
          </li>
          <li>
            "Bills Paid" lists the supplier's open bills, purchase bills and
            bills from the old books, the oldest due first, with "Bill Amount
            ₹", "TDS ₹", "Debit Notes ₹", "Paid Earlier ₹" and "Balance ₹", as
            on Accounts Payable; the grey line under a figure names what made it
            (the TDS section and any TDS Adjustment, the debit notes, the
            earlier payments). Tick a bill to pay it: "Pay Now ₹" fills with its
            balance and can be lowered for a part payment ("part · … left"). It
            can never be more than the balance.
          </li>
          <li>
            "On Account" is money paid over the ticked bills, an advance to the
            supplier. It shows on Accounts Payable as a minus line "On Account"
            until it is set against bills.
          </li>
          <li>
            "Advances To Use" lists the supplier's earlier "On Account" advances
            with what is "Left" of each. Tick one to use it on the ticked bills:
            "Use Now ₹" fills with what is left, up to the bills, and can be
            lowered. The bank then pays only the bills less the advances ("Less
            Advances Used", "Paid From Bank Now"); using an advance posts
            nothing more, because it was debited to the supplier when it was
            paid. When the advances cover the bills, the voucher is an "Advance
            Set-Off": no money moves, nothing posts, and no Pay To Account or
            UTR is needed. On Accounts Payable ("Bills" view), the "Set Off"
            button on an advance line opens a new payment with that advance and
            the supplier's oldest bills ticked. A voucher either uses advances
            or pays a new one On Account, not both. An advance cannot be
            cancelled while a voucher uses it: cancel that voucher first.
          </li>
          <li>
            "Advance Against Orders" lists the supplier's submitted purchase
            orders that are not cancelled or closed, with "Order Value",
            "Billed" and "Advance Earlier". An order already billed in full is
            left out: money for it is paid against its bills. Type an amount in "Advance Now ₹"
            to pay an advance against that order (an order whose credit term
            asks for an advance "with the order" shows that share under the
            box). It posts like any advance (Dr supplier, Cr bank), but it is
            kept for that order: it is not offered under "Advances To Use", and
            the purchase invoice of that order's goods adjusts it on Submit.
            One payment can carry advances for several orders and an "On
            Account" part for no particular order. A purchase order's "Create
            ▾" has "Advance Payment", which opens a new payment with the order
            and its advance share filled in. On a submitted payment the Owner
            can change the orders with "Tag to Order" (it posts nothing), down
            to no less than what bills have adjusted. When an order is closed
            or cancelled, what is left of its advance is a plain "On Account"
            advance again. A payment cannot be cancelled while a submitted bill
            adjusts its advance: cancel that bill first.
          </li>
          <li>
            A supplier with a foreign currency ledger (USD import suppliers) is
            paid in that currency. Each bill shows its balance in rupees and,
            under it, in its currency "at" the rate it was booked at (the import
            bill's exchange rate, as on the bill of entry); "Pay Now", "On
            Account" and advances are typed in the currency. Pick the mode "Wire
            Transfer (SWIFT)" and type the "Bank Rate" (₹ per USD) from the
            bank's debit advice (needed to Submit) and any bank "Charges ₹". The
            supplier is debited at each bill's own rate, the bank is credited at
            the bank rate plus charges, and the difference goes to the ledger
            "Exchange Gain or Loss" (charges to "Bank Charges"). Paying all of a
            bill clears it exactly in both currencies. A USD advance is kept at
            its own bank rate; using it on a bill booked at another rate posts
            the difference to "Exchange Gain or Loss" too.
          </li>
          <li>
            A bill already in another draft payment says "in draft payment of
            …". "Submit" checks every balance again, so a bill is never paid
            twice.
          </li>
          <li>
            "Save" keeps a draft and shows "Ledger Posting". Only the Owner can
            "Submit": it gives the payment its number and posts it, the supplier
            debited and the bank or cash ledger credited. The bills then show
            the payment under "Paid ₹" on Accounts Payable, and the purchase
            bill's "Connections" lists it.
          </li>
          <li>
            On a submitted payment, "Set UTR" (or "Change UTR") records the
            bank's reference. Each payment has its own UTR. The list's
            "Submitted, UTR Not Yet In" shows the payments still waiting for it.
            After "Save", the "Email Supplier: Payment Advice" box opens: "To"
            (the supplier's accounts contact first), "CC", "Subject" ("Payment …
            of ₹… - UTR …") and the message naming the bills, with the Payment
            Advice PDF attached. Check it and click "Send": it goes from the
            company's mailbox and a copy is written to the payment's "Activity".
            "Email Supplier" stays on the payment to send it again.
          </li>
          <li>
            "Print ▾" holds "Payment Advice" (for the supplier: each bill with
            its TDS, debit notes, what was paid earlier, paid now and still
            due), "Payment Voucher (office)" (the same with the Ledger Posting
            and Prepared, Checked and Approved By) and "Download PDF".
          </li>
          <li>
            "Cancel payment" on a submitted payment is the Owner's: the entries
            are reversed and the bills are open again. A purchase bill that a
            payment pays cannot be cancelled until the payment is.
          </li>
        </ul>
        <p>
          <b>Make Payment.</b> On Accounts Payable ("Bills" view) or Payment Due
          and Cash Outflow, tick bills of one or many suppliers and click "Make
          Payment". Give "Date", "Paid From" and "Mode" once; the popup shows
          one line per supplier with its bills, amount and "Pay To Account"
          ("Missing" when the supplier has no bank account). "Make n Drafts"
          makes ONE draft payment PER SUPPLIER, never one voucher for all, each
          bill paid in full. A supplier that already has a saved draft payment
          gets the ticked bills added to it ("Open Saved Draft") instead of a
          second draft. Open each draft to change a part payment, then the Owner
          submits it.
        </p>
        <p>
          <b>Bank Upload File.</b> Once the Owner has submitted the payments,
          click "Bank Upload File" on the Payment list. Pick "Paid From" (the
          bank) and "Payment Date On File" (the "Chq / Trn Date" column). It
          lists that bank's submitted NEFT, RTGS and IMPS payments that have no
          UTR yet and have not been put in a file, all ticked. "Type On File"
          shows N (NEFT and IMPS), R (RTGS of ₹2,00,000 or more) or I (the
          supplier also banks with HDFC). "Download CSV" saves the file in the
          bank's own bulk-upload layout (the same 28 columns and headings) to
          upload on the bank's site, and marks each payment "Sent to bank on …",
          so it is not put in a second file by mistake. Tick "Show already sent"
          to put a payment in a file again, if the bank refused the file. Once
          the bank has paid, set each payment's UTR.
        </p>
        <p>
          The list shows 25 payments a page, newest first, with a "Search" box
          above each heading and a click on a heading to sort. "Show" picks
          "Submitted", "Drafts", "Submitted, UTR Not Yet In", "Cancelled" or
          "All"; "Sent To Bank" gives the day a payment went into a bank file.
          Click a payment to see it at the right, with "Open" and "Print".
        </p>
        <Note>
          Anyone whose role may make accounts entries saves drafts; only the
          Owner submits or cancels a payment. The date must fall in an open
          month of a fiscal year.
        </Note>
      </>
    ),
  },
  {
    id: "receipts",
    title: "Receipts from customers",
    summary:
      "Record money received from a customer into a bank or cash ledger against its open invoices, with any TDS the customer deducted, and send a Receipt Advice.",
    body: (
      <>
        <p>
          A Receipt is money received from one customer. Open it from "Entry"
          in the top menu, then "Accounts", then "Receipt" (the list), and
          click "New Receipt"; or tick invoices of one customer on Accounts
          Receivable ("Bills" view) and click "Make Receipt".
        </p>
        <ul>
          <li>
            "Date", "Mode" (NEFT, RTGS, IMPS, UPI, Cheque, Cash or Wire
            Transfer), "Received In" and "Customer" are needed. "Received In"
            lists the bank ledgers, or the cash ledgers when the mode is "Cash".
            "UTR" (or "Cheque No") comes from the bank statement and is needed
            to Submit, but not for cash. A cheque also takes "Cheque Date" and
            "Drawn On" (the customer's bank).
          </li>
          <li>
            "Invoices Received" lists the customer's open invoices, sales
            invoices and bills from the old books, the oldest due first, with
            "Invoice Amount ₹", "Credit Notes ₹", "Received Earlier ₹" and
            "Balance ₹", as on Accounts Receivable. Tick an invoice: "Received
            Now ₹" fills with its balance and can be lowered for a part
            payment.
          </li>
          <li>
            If the customer deducted TDS, pick its section under "TDS Deducted
            ₹" (194Q for goods, 194C for job work, 194J for services). The TDS
            fills with the section's rate on the invoice's taxable value (the
            grey line shows the working) and "Received Now" drops by the same;
            type the customer's own figure if it differs. The invoice is
            settled by both together, and they can never be more than its
            balance. "Left ₹" is what stays due on the invoice.
          </li>
          <li>
            "On Account" is money received over the ticked invoices, an
            advance from the customer. It shows on Accounts Receivable as a
            minus line until it is set against invoices.
          </li>
          <li>
            "Advance Against Orders" lists the customer's submitted sales
            orders that are not cancelled or closed (an order On Hold too),
            with "Order Value", "Invoiced" and "Advance Earlier". An order
            already invoiced in full is left out: money for it is received
            against its invoices. Type an
            amount in "Advance Now ₹" to take an advance against that order (an
            order that asks for an advance, by its credit term "with the order"
            or the "Advance %" of its export terms, shows that share under the
            box). It posts like any advance (Dr bank, Cr customer), but it is
            kept for that order: it is not offered under "Advances To Use", and
            the sales invoice of that order's goods adjusts it on Submit. One
            receipt can carry advances for several orders and an "On Account"
            part for no particular order. A sales order's "Create ▾" has
            "Advance Receipt", which opens a new receipt with the order and its
            advance share filled in. On a submitted receipt the Owner can change
            the orders with "Tag to Order" (it posts nothing), down to no less
            than what invoices have adjusted. When an order is closed or
            cancelled, what is left of its advance is a plain "On Account"
            advance again. On Accounts Receivable the advance line names its
            orders ("On Account · against …"). A receipt cannot be cancelled
            while a submitted invoice adjusts its advance: cancel that invoice
            first.
          </li>
          <li>
            Cash of ₹2,00,000 or more from one customer in a day is not allowed
            (Income-tax Act s.269ST): "Submit" refuses it. The limit is kept as
            a dated rule, so a change in the law is a new rule, not a change to
            the program.
          </li>
          <li>
            An invoice already in another draft receipt says "in draft receipt
            of …". "Submit" checks every balance again, so an invoice is never
            settled twice.
          </li>
          <li>
            "Save" keeps a draft and shows "Ledger Posting". "Submit" is for the
            Accounts role (and the Owner): it gives the receipt its number and
            posts the bank or cash ledger (debit, what came in), "TDS
            Receivable" (debit, the customer's TDS, made for the company the
            first time) and the customer (credit, both). The invoice then shows
            the receipt under "Received ₹" on Accounts Receivable, and the sales
            invoice's "Connections" lists it.
          </li>
          <li>
            On a submitted receipt, "Email Customer" opens the mail with the
            Receipt Advice attached: "To" (the customer's accounts contact
            first), "CC", "Subject" and a thank-you message naming the invoices
            (and asking for the TDS certificate when TDS was deducted). Click
            "Send": it goes from the company's mailbox and a copy is written to
            the receipt's "Activity".
          </li>
          <li>
            "Print ▾" holds "Receipt Advice" (for the customer: each invoice
            with its credit notes, what was received earlier, received now, the
            TDS and what is still due), "Receipt Voucher (office)" (the same
            with the Ledger Posting and Prepared, Checked and Approved By) and
            "Download PDF".
          </li>
          <li>
            "Cancel receipt" on a submitted receipt is the Owner's: the entries
            are reversed and the invoices are open again. A sales invoice that a
            receipt is against cannot be cancelled until the receipt is.
          </li>
        </ul>
        <p>
          <b>Make Receipt.</b> On Accounts Receivable ("Bills" view), tick the
          invoices of one customer and click "Make Receipt": a draft receipt
          opens with them ticked in full. Change what came in and the TDS, then
          Submit. A customer that already has a saved draft receipt gets the
          ticked invoices added to it ("Open Saved Draft") instead of a second
          draft.
        </p>
        <p>
          <b>Using an earlier advance.</b> Money taken "On Account" is an
          advance from the customer. When the customer picked on a Receipt has
          advances with something left, an "Advances To Use" box lists them
          above the invoices, with what was received, what was used earlier
          (and on which invoices), what is left and "Use Now". Tick the
          invoices, then tick the advance: "Use Now" takes what is left of it,
          up to the invoices ticked, and can be lowered. The bank then gets only
          the invoices less the advances used. Using an advance posts nothing
          more, because it was credited to the customer when it came in; a
          receipt cannot take a new On Account and use an old advance at once.
        </p>
        <ul>
          <li>
            When the advances cover the invoices, the receipt is an "Advance
            Set-Off": no money comes in now, the UTR (or Bank Reference and
            Bank Rate) is not needed, it gets its own receipt number, and only
            TDS deducted on it posts.
          </li>
          <li>
            On Accounts Receivable ("Bills" view) an advance line has a "Set
            Off" button: it opens a new receipt for that customer with the
            advance ticked and its oldest open invoices ticked up to it.
          </li>
          <li>
            To reverse a set-off, the Owner cancels that receipt ("Cancel
            receipt"): the advance is free again and the invoices are open
            again. An advance cannot be cancelled while a receipt uses it;
            cancel that receipt first.
          </li>
          <li>
            A foreign currency advance is used in its currency at its own rate;
            the rupee difference from the invoices' booked rates goes to
            "Exchange Gain or Loss".
          </li>
          <li>
            The Receipt Advice shows "Less advance …" under the invoices, and
            the advance line on Accounts Receivable shrinks as it is used and
            goes once nothing is left.
          </li>
        </ul>
        <p>
          <b>A customer billed in a foreign currency.</b> When the customer's
          ledger is in a currency other than rupees (USD, EUR, GBP or any
          other), the receipt is in that currency and comes through the bank
          (Cash and UPI are not offered; "Wire Transfer (SWIFT)" is the usual
          Mode):
        </p>
        <ul>
          <li>
            The invoices show in the currency at the rate each was booked at
            ("Booked Rate", the export invoice's rate), with the rupees under
            the invoice amount.
          </li>
          <li>
            Type "Bank Rate" (rupees per unit, from the bank's credit advice)
            and the "Bank Ref" (the SWIFT or inward reference); both are
            needed to Submit.
          </li>
          <li>
            On each ticked invoice type what came in under "Received" and, in
            "Bank Charges", what the foreign banks kept on the way. Together
            they settle the invoice, so a short remittance because of bank
            charges still closes the invoice in full. "On Account" keeps money
            that came before shipment as an advance in the currency.
          </li>
          <li>
            Under the table the screen shows the rupees: into the bank and
            bank charges at the bank rate, the invoices at their booked rates,
            and the "Exchange Gain" or "Exchange Loss". Submit posts Dr the
            bank, Dr "Bank Charges", Cr the customer at the booked rates, and
            the difference to "Exchange Gain or Loss" (Cr a gain, Dr a loss).
            There is no TDS for an overseas customer.
          </li>
          <li>
            "Purpose" (the purpose code) is P0102 (realisation of export invoices) or P0103
            (advance before shipment); left empty it is chosen from what is
            ticked. "FIRC No" (the FIRC or e-BRC number) can be typed on the form or, once the
            bank issues it, on the submitted receipt with "Set e-BRC No".
          </li>
          <li>
            The "Export Realisation" box at the right shows, for each export
            invoice, its shipping bill, the FOB declared, what has been realised
            so far and the date by which it must come in (9 months from the
            shipping bill).
          </li>
          <li>
            The Receipt Advice and Receipt Voucher prints show every figure in
            the currency, with "Bank Charges" in place of TDS, and the bank
            rate, Purpose Code and e-BRC number.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "contra-entries",
    title: "Contra entries",
    summary:
      "Move money between your own bank and cash ledgers: cash put into the bank, cash drawn out, or one bank account to another.",
    body: (
      <>
        <p>
          A Contra Entry moves money between two of the company's own bank or
          cash ledgers. Open it from "Entry" in the top menu, then "Accounts",
          then "Contra Entry" (the list), and click "New Contra Entry".
        </p>
        <ul>
          <li>
            "Date", "Mode", "Amount ₹", "From" and "To" are needed. "Mode" is
            "Cash Deposit", "Cash Withdrawal", "Bank Transfer" or "Cheque".
          </li>
          <li>
            "From" and "To" list only ledgers under Cash-in-Hand, Bank Accounts
            and Bank OD, and the two must be different. Under each the grey line
            shows its balance on the entry's date ("Dr" is money held; a bank
            overdraft shows "Cr").
          </li>
          <li>
            "Ref No" is the bank slip, UTR or cheque number; it is not needed to
            Submit. "Narration" says what the money was for.
          </li>
          <li>
            "Entries on Submit" shows what will post: "To" is debited and "From"
            credited with the amount. There is no party, no GST and no stock.
          </li>
          <li>
            "Save" keeps a draft. "Submit" is the Owner's: it gives the entry
            its number from the contra series (CV) and posts the two ledgers.
            Cash going out may not take a cash ledger below zero on the entry's
            date: "Submit" refuses it and says how much the ledger has.
          </li>
          <li>
            "Print ▾" holds "Contra Voucher" (the office paper: Transfer and
            Bank Details boxes, the ledger posting, the amount in words, the
            narration and Prepared, Checked and Approved By) and "Download PDF".
          </li>
          <li>
            A submitted entry is never changed. "Cancel entry" is the Owner's:
            it asks why, and the entries are reversed on the entry's own date.
            A draft can be cancelled by whoever may make one.
          </li>
          <li>
            The "Attachments" box takes the deposit slip or bank advice, also
            after Submit.
          </li>
        </ul>
        <p>
          The list shows 25 entries a page, newest first, with a "Search" box
          above each heading and a click on a heading to sort. "Show" picks
          "Submitted", "Drafts", "Cancelled" or "All". Click an entry to see it
          at the right, with "Open" and "Print".
        </p>
      </>
    ),
  },
  {
    id: "journal-entries",
    title: "Journal entries",
    summary:
      "Move an amount from one ledger to another when no other entry fits: discounts, write-offs, provisions and corrections. Dr and Cr must be equal.",
    body: (
      <>
        <p>
          A Journal Entry posts amounts to ledgers directly. Open it from
          "Entry" in the top menu, then "Accounts", then "Journal Entry" (the
          list), and click "New Journal Entry".
        </p>
        <ul>
          <li>
            The "Journal Entry" box holds "Date", "Ref No" (a letter or note it
            comes from, not needed to Submit), "Branch" and "Narration".
          </li>
          <li>
            "Lines" takes one ledger a line, with its amount in "Dr ₹" or in
            "Cr ₹", never both. Type a few letters in "Ledger" to find it; the
            grey line under it shows its group, and for a customer or supplier
            its balance on the entry's date. A new empty line appears as you
            fill the last one; "×" removes a line.
          </li>
          <li>
            For a customer or supplier line, "Against" lists its open bills with
            what is left on each. Pick the bill the line settles, or leave it as
            "On Account". Accounts Payable and Accounts Receivable then show the
            bill lowered, or the On Account line on its own. A line may not take
            more off a bill than is left on it.
          </li>
          <li>
            Bank and cash ledgers are not offered: use Payment, Receipt or
            Contra Entry for money. Stock ledgers are not offered either, and
            there is no GST on a journal.
          </li>
          <li>
            The "Total" row adds up both sides and says "Dr and Cr are equal"
            or the difference. "Save" keeps a draft even when they differ.
            "Submit" is the Owner's: it needs Dr and Cr equal, gives the entry
            its number from the journal series (JV) and posts each line.
          </li>
          <li>
            "Print ▾" holds "Journal Voucher" (the office paper: the Entry and
            Parties In This Entry boxes, the numbered lines with "Against", the
            amount in words, the narration and Prepared, Checked and Approved
            By) and "Download PDF".
          </li>
          <li>
            A submitted entry is never changed. "Cancel entry" is the Owner's:
            it asks why, the lines are reversed on the entry's own date, and any
            bill it settled is open again. A purchase or sales invoice with a
            journal against it cannot be cancelled until the journal is.
          </li>
          <li>
            The "Attachments" box takes the papers the entry comes from, also
            after Submit.
          </li>
        </ul>
        <p>
          The list shows 25 entries a page, newest first, with a "Search" box
          above each heading and a click on a heading to sort. "Show" picks
          "Submitted", "Drafts", "Cancelled" or "All". Click an entry to see it
          at the right, with "Open" and "Print".
        </p>
      </>
    ),
  },
  {
    id: "tds-check",
    title: "TDS check and TDS adjustments",
    summary:
      "Check each supplier's TDS for the year, and put right a bill where TDS was missed or is wrong.",
    body: (
      <>
        <p>
          Run the TDS Check before each quarter's TDS return. Open it from
          "Entry" in the top menu, then "Accounts", then "TDS Check". It works
          out again every submitted purchase bill of the "Financial Year",
          supplier by supplier and in date order, with today's masters: the "TDS
          Section" on the item or ledger, the supplier's PAN and "Deductee
          Type", and the section's rates and limits on the bill's date. A
          section chosen by hand on a bill stays as chosen. So a bill entered
          before its item had a TDS Section shows up here. Such a bill also
          counts in the supplier's "Year So Far" on later bills: a goods bill
          entered before its items had 194Q still counts towards the year's
          ₹50,00,000, even though no TDS was due on it. With "Show" at "Only
          with something to put right" a supplier below the limit with its
          sections all on its bills is not listed; pick "All suppliers" to see
          it as "Below limit". Limits go by PAN: supplier ledgers that share a
          PAN run as one year, in date order, though each keeps its own line
          (its adjustment debits that ledger), marked "Same PAN as …".
        </p>
        <ul>
          <li>
            The list has one line per supplier ledger and section: "Bills",
            "Before GST ₹", "TDS Due ₹", "TDS Deducted ₹" (on the bills, plus
            submitted TDS Adjustments), "Short (Excess) ₹", "No Section On Bill"
            and "Result": "Short", "Excess", "Section missing", "Matches" or
            "Below limit". "Section missing" means no TDS is owed, but bills had
            no section (or another one) when billed, because the item or ledger
            got its section later. "Show" picks "Only with something to put
            right" or "All suppliers"; each column has its own search. "Check
            Again" runs it afresh.
          </li>
          <li>
            Double-click a line (or click it, then "Open") to see that
            supplier's bills one by one: "Year So Far ₹", "Section On Bill",
            "TDS Due ₹", "Deducted ₹", the gap and "Why".
          </li>
          <li>
            "Put It Right" shows what can be put right. "Make TDS Adjustment"
            (or "Set Section", when only sections are missing) opens a new TDS
            Adjustment for those bills.
          </li>
          <li>
            "TDS Returns" lists the year's four quarters. When a quarter's
            return is filed, click "Mark Filed" and give "Filed On" and the
            "Acknowledgement No". From then on that quarter's bills cannot be
            adjusted, an adjustment cannot be dated in it or cancelled from it,
            and its bills with TDS cannot be cancelled. Only an Owner can
            "Remove mark" if it was marked by mistake.
          </li>
        </ul>
        <p>
          <b>TDS Adjustment.</b> A submitted bill is never changed, so a gap is
          put right on a TDS Adjustment (also under "Entry" › "Accounts" › "TDS
          Adjustment", which lists them). "Supplier", "Section" and "Kind" come
          from the TDS Check and show as plain text; "Date" is the day the TDS
          is deducted, and "Remarks" are your own.
          "Bills Covered" lists each bill with "TDS On ₹", "Rate %", "TDS Due
          ₹", "Deducted ₹" and "This Adjustment ₹", the gap the TDS Check finds;
          it cannot be typed and is worked out again on "Submit". Untick a bill
          to leave it out. For TDS missed, "Months Late" and "Interest ₹" show
          the interest for deducting late (a month or part of one, from the
          bill's date), to pay with the TDS challan; it is not posted. An
          adjustment dated on the bill's own date (entered backdated) deducts on
          time, so it has no interest.
        </p>
        <p>
          The list shows 25 adjustments a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the adjustments, not just this page: dates as they show
          (25-08-2026, 08-2026 or Aug), amounts with or without commas. Click a
          heading to sort by it, again to reverse. Print or Download PDF under
          "Actions" holds every entry found, on all pages.
        </p>
        <ul>
          <li>
            "Save" keeps a draft and shows "Ledger Posting". "Submit" gives it
            its number and posts it. TDS missed ("Deduct short TDS"): the
            supplier is debited and "TDS Payable" for the section credited, so
            the supplier owes that much (or is paid that much less). TDS
            deducted in excess ("Give back excess TDS"): the other way; use it
            only while that TDS is not yet paid to the government.
          </li>
          <li>
            A section missed on a bill that owes nothing ("Set section only"):
            the bill's line shows "Section only" at ₹0, and nothing is posted.
            The adjustment records the section against the bill, so it counts
            under that section from then on. A bill that is short gets its
            section recorded by the same adjustment that deducts the TDS.
          </li>
          <li>
            The bill's own "TDS" box then lists "TDS adjusted later" with the
            adjustment's number (or "Section … set later" for a ₹0 one, with the
            date and who submitted it), and "Total TDS on This Bill", so the
            bill shows all the TDS deducted against it (payment advices to
            suppliers will show the same).
          </li>
          <li>
            "Cancel adjustment" asks why and reverses the entries; the bills
            show their gap (or missing section) again. A bill named on a
            submitted adjustment cannot be cancelled until the adjustment is.
          </li>
          <li>
            The "Attachments" box keeps working papers. "Print ▾" › "TDS
            Adjustment" gives the adjustment as a report: its details, the bills
            with their TDS due, deducted, adjustment and interest, and the
            "Ledger Posting". "Download PDF" saves it.
          </li>
        </ul>
        <Note>
          The TDS Check and TDS Adjustments are for roles that may see the books
          (Accountant, Owner); "Mark Filed" needs the right to submit accounts
          entries. The interest rate and the treatment of excess TDS are to be
          confirmed by the CA.
        </Note>
      </>
    ),
  },
  {
    id: "tds-payments",
    title: "TDS payments",
    summary:
      "Pay the TDS deducted in a month to the government, and keep each section's challan with it.",
    body: (
      <>
        <p>
          TDS deducted on bills in a month is paid to the government by the 7th
          of the next month (30 April for March). Open "Entry" › "Accounts" ›
          "TDS Payment" and click "New TDS Payment".
        </p>
        <ul>
          <li>
            "TDS Of" is the month the TDS was deducted in (last month to start
            with). "Sections" lists each section with TDS that month: "Deducted
            ₹" comes from that section's "TDS Payable" ledger (bills, debit
            notes and TDS Adjustments dated in the month), so it always matches
            the books; "Paid Earlier ₹" is what other TDS payments for the month
            paid; "Left ₹" is the rest. Every section with something left is
            ticked, with "Pay Now ₹" at what is left; untick a section or type
            less to pay part of it. More than is left is refused.
          </li>
          <li>
            "Paid From" is the bank. "Interest ₹" is for paying late, if any,
            and is booked to the "Interest on Late TDS" ledger.
          </li>
          <li>
            "For the Income Tax Portal" shows what to type when making the
            challan: the TAN, "Major Head" (0020 when the company is a company,
            0021 for an LLP or firm), "Minor Head" 200, and each section's
            "Payment Code" and amount. The challan is made on the income tax
            portal under "e-Pay Tax" and paid by net banking or NEFT; no system
            can make or pay it for you.
          </li>
          <li>
            "Save" keeps a draft and shows "Ledger Posting". Only the Owner can
            "Submit": it gives the number and posts "TDS Payable" of each
            section on the debit side (and the interest), and the bank on the
            credit side.
          </li>
          <li>
            Once the bank has paid, open the payment and click "Set Challan":
            type each section's "BSR Code" (7 digits), "Challan Date" and
            "Serial No" from the bank's receipt, then "Save Challan". This posts
            nothing. The payment then shows "Challan In"; the list's "Challan
            Not Filled In" view shows the ones still to do. Attach the challan
            receipt in "Attachments".
          </li>
          <li>
            "Cancel payment" (the Owner, once submitted) asks why and reverses
            the entries; the TDS shows as left to pay again.
          </li>
          <li>
            On the 3rd of each month a bell tells the Owner and the accountants
            of last month's TDS still unpaid, by section.
          </li>
        </ul>
        <p>
          <b>Download Challans.</b> On the TDS Payment list, "Download Challans"
          brings in the challans the government holds for the company's TAN (its
          challan status, or CSI, file) and matches them to the TDS payments.
        </p>
        <ul>
          <li>
            Pick "From" and "To" (the dates the challans were deposited), type
            the "Mobile" registered for the TAN and click "Send OTP". Type the OTP that comes to that mobile
            and click "Download". The mobile is remembered for next time.
          </li>
          <li>
            Or download the CSI file yourself from the bank or the TIN site and
            click "Upload CSI File". A challan already brought in is never added
            twice.
          </li>
          <li>
            Each challan matches a submitted TDS Payment section that has no
            challan yet, of the same amount (or the payment's only section with
            its interest), paid within 10 days of the deposit date. The section
            then gets the challan's BSR code, date and serial number, as "Set
            Challan" does. "Challans" lists each one with "Matched To"; one with
            nothing to match says "Not in books", with "Make TDS Payment" to
            enter it. The Owner can "Unmatch" a wrong match.
          </li>
          <li>
            Cancelling a TDS payment lets its challans go, so they match the
            corrected payment at the next download or upload. Lines of the file
            that could not be read are listed after the download, never guessed.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "form-131",
    title: "Form 131 certificates",
    summary:
      "Get each supplier's quarterly TDS certificate (Form 131, earlier Form 16A) from TRACES, check it against the books, and email it.",
    body: (
      <>
        <p>
          After each quarter's TDS return is processed (about two weeks after
          filing), TRACES makes one TDS certificate per supplier: Form 131,
          earlier called Form 16A. Open "Reports" › "Purchase" › "Form 131
          Certificates" and pick the "Quarter" (from tax year 2026-27).
        </p>
        <ul>
          <li>
            Once, the Owner clicks "Save TRACES Login" and types the TRACES
            password for the company's TAN. It goes to Sandbox, which keeps it
            and signs in to TRACES for you; MyERP does not keep the password.
            "Change TRACES Login" replaces it.
          </li>
          <li>
            "Get From TRACES" asks for the quarter's certificates. TRACES takes
            from a few minutes to some hours: "From TRACES" shows how it stands,
            "Check Now" asks again, the page is checked every hour, and a bell
            tells you when they are in.
          </li>
          <li>
            "Suppliers" lists each supplier with TDS in the quarter: "TDS In Our
            Books ₹" (as the TDS Register has it, by PAN) beside "TDS On
            Certificate ₹" (read from the PDF; "See PDF" when it cannot be
            read). A difference shows in amber, usually a challan not matched or
            a return still to be corrected. "Form 131 PDF" opens the
            certificate. A supplier missing from TRACES shows "Not on TRACES".
          </li>
          <li>
            Tick suppliers ("Tick Not Yet Emailed" ticks those not mailed yet)
            and click "Email Ticked Suppliers": each gets one mail from the
            company's mail account, to its first email (accounts contacts
            first), a copy to you, with its certificate attached. A ticked
            supplier whose certificate differs from the books stops the mail
            until you untick it or click "Email Anyway". "Emailed" shows the
            date and address.
          </li>
        </ul>
        <Note>
          Sandbox charges for each request to TRACES. The quarterly TDS return
          (Form 140, earlier 26Q) itself is filed outside MyERP for now.
        </Note>
      </>
    ),
  },
  {
    id: "sales-orders",
    title: "Sales orders",
    summary:
      "What a customer asks the company for: the rate it pays, where the goods go out from, stock on hand, and the order confirmation mail.",
    body: (
      <>
        <p>
          A sales order says what a customer asked for, at what rate and by
          when. It is the first step of sales: the pick list, the delivery note
          and the sales invoice follow from it. A sales order posts nothing to
          the books or to stock.
        </p>
        <p>
          The list shows 25 orders a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          orders, not just this page: dates as they show (25-08-2026, 08-2026 or
          Aug), amounts with or without commas. Click a heading to sort by it,
          again to reverse. Totals add up every entry found, on all pages, and
          Print or Download PDF under "Actions" holds them all.
        </p>
        <h3>Find the sales orders</h3>
        <p>
          Click "Entry" in the top menu, point at "Sales" and click "Sales
          Order". "Entry" shows the sales part only when the company picked at
          the top right uses the Sales module and your role may see sales. The
          list works like the purchase order list: "Open (drafts and ordered)"
          shows first, every column has its own "Search" box, and clicking an
          order shows its details at the right with "Open", "Duplicate" and
          "Print". "Duplicate" (also on the order's own page) starts a new draft
          order copied from it, ready to change and submit.
        </p>
        <h3>Make a sales order</h3>
        <ol>
          <li>Click "New sales order".</li>
          <li>
            "Customer and Dates" has the "Customer" in a wide box with
            "Salesman", "Transporter", "Credit Term" and "Despatch" under it,
            and the dates on the right: "Order Date", "Delivery Date", "PO No"
            and "PO Date" (the customer's purchase order). A green "i" beside a
            name says more.
          </li>
          <li>
            Pick the "Customer". The line under it
            shows its GSTIN, what it owes now ("Outstanding") and its credit
            limit. A new customer can be made with 'Create "…"', which opens the
            "Add ledger" form under "Sundry Debtors". The customer's "Salesman",
            "Credit Term" and "Transporter" fill in by themselves; you can
            change them for this order. "Transporter" is "By Customer" when the
            customer collects the goods.
          </li>
          <li>
            Fill in the "Order Date" and the "Delivery Date" (the date the
            customer wants the goods by; an order cannot be saved without it),
            and if you like the customer's "PO No" and "PO Date".
          </li>
          <li>
            Pick "Despatch" (where the goods go from: "Despatch From" on the
            list and the print): a branch, or one area of a branch (shown as
            "Branch › Area", with how many racks it has). With an area picked,
            stock is counted only in that area and the racks and bins in it;
            with a branch, in the whole branch. Branches that keep no stock are
            not offered.
          </li>
          <li>
            Under "Addresses", "Bill From" starts as the despatch branch. Pick
            the "Customer Billing Address" and the "Ship To" address from the
            customer's addresses (its billing and shipping ones to start with).
            The billing address's state decides the GST: the same state as "Bill
            From" gives CGST + SGST, another state IGST. An overseas customer
            pays no GST, and its order also has "Notify Party": its address
            ticked "Notify" to start with, any other of its addresses, or none
            for "Same as consignee". The Proforma, Export Invoice and shipping
            instructions print it.
          </li>
          <li>
            Under "Customer Contacts" tick who gets the order confirmation by
            mail. The main contact and the sales contacts are ticked to start
            with.
          </li>
          <li>
            Under "Items" pick each item. Only items the customer may buy are
            offered (as set on the customer's "Products" tab). Type part of the
            item's name or its item no. to find it: the list shows the first 50
            that match, so type more to narrow it. Under the item name the line
            shows its item no. and HSN. The "Unit" starts as the item's sales
            unit; you can pick any other unit of the item, and no other. The
            "Rate" fills in by itself, with where it came from under it: first
            the customer's own price, then its price list. Such a rate is
            locked: it shows grey with a 🔒 and cannot be typed over; to change
            it, change the price list or the customer's "Item Prices". The
            item's MRP is never used. When the customer has no price for the
            item the "Rate" stays empty: type it, and the line says "Typed (no
            price set)". Opening a saved draft, "Duplicate", or changing the
            customer or the date reads the prices again. Delivery notes, sales
            invoices and returns keep the order's rate. "In Stock" shows what is
            at the "Despatch From" place, in the line's unit; it turns red when
            the quantity ordered is more than that.
          </li>
          <li>
            Goods we bill but never send, such as printing cylinders, plates and
            punching dies that stay with the printer, are items with "Maintain
            stock" off. Put them on an ordinary line: the line shows "Not Sent".
            They get no pick list, no bins and no e-way bill of their own; the
            order's first Delivery Note carries them in full without moving any
            stock, so they are billed on the order's first Sales Invoice. When
            an order has only such lines, there is nothing to pick: after
            "Submit" use "Create ▾" › "Sales Invoice", which makes the draft
            invoice at once (and "Open Saved Draft: Sales Invoice" opens it
            again). Note that an e-way bill made with the e-invoice covers the
            whole invoice, so a cylinder billed on the same invoice as goods
            that travel is in its value.
          </li>
          <li>
            Under "Charges" add freight, packing or other charges billed to the
            customer. Each is a service item ticked "Use as Sales Charge" in the
            Items master (in the "Switches" panel).
          </li>
          <li>
            Under "Terms and Notes" the customer's own set of sales terms (else
            the company's default) fills in under "Terms Set" and "Terms";
            change the text if needed. The "Note" is internal and not printed. Add files under "Attachments".
          </li>
          <li>
            Click "Save" to keep a draft (the page stays open) or "Submit" to
            give the order its number. "Close" brings you back to the list.
          </li>
        </ol>
        <h3>Orders in the customer's currency and the Proforma Invoice</h3>
        <p>
          An overseas customer whose "Export" box (Masters › Parties) names a
          currency, say USD, is sold to in that currency:
        </p>
        <ul>
          <li>
            The rates on the lines are typed in it ("Rate USD"), and the totals
            show in it. The order takes no "Charges": on a CIF sale, freight and
            insurance are in the price.
          </li>
          <li>
            "Export Details" asks for the "Booking Rate ₹", the rupees you expect
            for one unit of the currency now. Reports value the order at it; the
            sales invoice later uses the customs rate typed under its own
            "Export Details", and prices its lines again at that rate.
          </li>
          <li>
            The other fields ("Terms Of Delivery" and "Place", "Advance %",
            "Payment", "Port Of Loading", "Port Of Discharge", "Final
            Destination", "Shipment By", "Mode", "Containers", "Valid Till",
            "Freight (est.)" and "Insurance (est.)") fill in from the
            customer's "Export" box and the last order to them, and can be
            changed for this order.
          </li>
          <li>
            "Print ▾ › Proforma Invoice" prints the order for the buyer's
            advance and import permits, in the same aligned layout as the Export
            Invoice: Buyer, Consignee and Notify Party,
            the shipment terms, each item by its "Export Description" with our
            code under it, prices in the currency, the advance due now, the
            packing (cartons, net and gross weight, CBM, from the items' unit
            weights and sizes), and our bank for the remittance with its SWIFT,
            "AD Code" and correspondent bank (the bank ledger chosen under
            Company › Printing). It is not a tax invoice and posts nothing.
          </li>
        </ul>
        <h3>Export orders under advance and EPCG licences</h3>
        <p>
          When the customer is an overseas party, each line gets two more
          pickers under the item, so that the export counts towards the
          company's licences:
        </p>
        <ul>
          <li>
            "Advance Licence · Export S.No": the line's quantity is split over
            the company's open advance licences whose export line has this item
            under "Our Items". It fills in by itself: the licence whose "Export
            Obligation Till" comes first takes what it still has left to export,
            the next takes the rest, and anything no licence has room for is a
            plain export. For example, if one licence has only 100 left, it
            takes 100 and the next licence takes the balance. You can change a
            licence or its quantity, remove one with ✕, or add one with "+ Add
            Licence"; after that the split no longer fills in by itself for that
            line. The line under the pickers says how much is a plain export, or
            "adds up to …" when the licences take it all. "Save" and "Submit"
            refuse a split that takes more than the line's quantity, or more
            than a licence still has left (its obligation, less what was
            exported, less what other submitted export orders hold).
          </li>
          <li>
            "EPCG Licence": the EPCG licence this line's export counts for. Only
            the company's own open EPCG licences whose "Products That Count"
            hold the item's HSN are offered; when only one fits, it fills in by
            itself. Pick "None" if the export should not count there.
          </li>
          <li>
            "Advance Licences On This Order" and "EPCG Licences On This Order"
            show, for each licence, the obligation, what was exported or counted
            so far, what other submitted orders hold, this order, and what is
            still to export after it. Click a licence number to open it. The
            submitted order shows the licences under each item.
          </li>
          <li>
            Customers in India see none of this. The split goes on to the
            delivery note and the sales invoice by itself (the licence that ends
            first is used up first when only part of a line is sent). The export
            counts on the licences from the sales invoice, once its shipping
            bill is typed (see "Sales invoices").
          </li>
        </ul>
        <h3>Credit limit</h3>
        <p>
          When what the customer owes plus this order is more than its credit
          limit, a note says so at the top of the form and of the order. It is a
          warning only: the order can still be saved and submitted.
        </p>
        <h3>Minimum order value and "On Hold"</h3>
        <p>
          A customer may have a "Minimum Order Value" (in its "GST And Credit"
          section, per company). The words under the Customer box show it, and
          while the items come to less, before GST, the "Totals" panel shows
          "Minimum Order" in red with a note. Freight and other charges do not
          count towards it.
        </p>
        <p>
          On "Submit" such an order still gets its number, but its status is "On
          Hold": no pick list or purchase orders are made, and the Stock Check
          leaves it out. At once a mail goes, from the company's mailbox, to the
          contacts ticked to get the order by mail (else the customer's main
          contact) and to the salesman (the email in "People"), with a copy to
          you and the order's PDF (printed "ON HOLD"), saying the order is below
          the minimum and asking to increase it. The salesman and the Sales
          people get a bell notice. If the mailbox is not set up, the order says
          "Not mailed" and why; "Email Customer" then opens the same mail to
          send by hand.
        </p>
        <p>
          The yellow note on the order says what was short and who was mailed.
          The list shows such orders under "Open" and "On Hold". The hold ends
          in one of two ways: "Edit Order" to add to the order and "Submit"
          again (once the items reach the minimum it goes ahead as usual,
          keeping its number; still short, it stays on hold and is mailed
          again), or "Release Hold", for people whose role may cancel sales
          orders, which accepts the order as it is. Either way the pick list and
          purchase orders are then made, and the Activity keeps a note. "Cancel
          order" also works on an order on hold.
        </p>
        <h3>Invoice discount</h3>
        <p>
          A customer may have an "Invoice Discount (%)" (in its "GST And Credit"
          section, per company). The order takes it when it is first saved and
          keeps it: a later change on the customer reaches new orders only. Each
          item line is worth its quantity times its rate less the discount, shown
          as "less 2%" under the line's amount, and GST is worked on the value
          after the discount, line by line. Items ticked "No Invoice Discount"
          on the item, and freight and other charges, keep their full value. The
          "Totals" panel shows "Items" before the discount, the "Invoice
          Discount" taken off, and the "Taxable Value" after it. The Minimum
          Order Value counts the items before the discount.
        </p>
        <p>
          The sales invoice takes the same discount from the order, line by
          line; its print shows "Items before Discount" and "Less: Invoice
          Discount" in the totals, and the e-invoice gives each line's discount
          in its own field. Sales are booked after the discount: the Sales
          Ledger gets the value after it, and there is no separate discount
          ledger. A credit note gives back the value after the discount, so the
          customer is never credited more than was billed.
        </p>
        <h3>After Submit</h3>
        <p>
          The order's page says "Submitted as …" with the date and time. "Email
          Customer" mails the order confirmation, with the order as a PDF, to
          the ticked contacts; a copy goes in the order's Activity. "Print ▾"
          holds "Sales order" and "Download PDF". The print shows each quantity
          in the item's stock unit ("240 Nos") with, under it, the quantity in
          the unit just above ("10 Case"); the rate is always per stock unit.
          Goods go to the billing address when the order has no other "Ship To".
          The company's bank account and UPI QR code print under "Payment
          Details" once they are set under Company › "Printing". Submit first
          checks every stock line at the order's "Despatch From" (stock there
          less what open pick lists and manufacturing orders keep aside;
          Quarantine and Rejected batches left out). When every line is in
          stock, Submit makes the order's pick list (see "Pick lists"). When any
          line is short, no pick list is made: the order shows "Waiting for
          Stock" (also a view of the list), "Items" gets a "Free Now" column,
          and each short item goes to its Main Fulfilment as described under
          "Purchase orders for shortages" below. Each time a Goods Receipt, a
          received Stock Transfer, a Stock Adjustment that finds goods or an
          Opening Stock entry brings goods into the branch, the orders there
          that are waiting are checked again, earliest "Delivery Date" first,
          and the first one with every line in stock gets its pick list. An open
          pick list that came out short ("Nothing found") and that nobody has
          started scanning chooses its bins again at the same time, once its
          place holds everything. No part pick list is made by itself; if the
          customer agrees to a part despatch, "Create ▾" › "Pick List" asks "n
          of m items in stock. Make a pick list for what is in stock?" and the
          rest goes on waiting. "Customer Provided" items are not offered in the
          order's item picker and cannot be put on a sales order: they are the
          customer's own goods. Once there is a pick list, a note at the top
          says whether every item was found in stock, with "Open Pick List", and
          the boxes under it count the pick lists, delivery notes and invoices
          made from the order. "Create ▾" holds "Pick List" (a new one, when the
          order has none that is open or picked) and "Sales Invoice" (once the
          pick list is submitted: the invoice sends the goods; see "Sales
          invoices"). The "Delivered" box shows, per item, what was
          ordered, sent and still to go; "Close Line" (with a reason) closes a
          balance that will not be sent, and "Reopen Line" opens it again.
          "Close Order…" at the top closes every line still to go at once, with
          one reason. Before you confirm, a yellow "What closing does" box shows
          what will happen: the balance stops counting as wanted (Stock Check,
          reorder and picking leave it out); a pick list that kept stock aside
          for the line lets go of it, and a pick list left with nothing to pick
          is cancelled; draft purchase orders, manufacturing orders and stock
          transfers made from the order for that item are listed with links, but
          are not changed, so cut or cancel them yourself. Submitted ones are
          never touched. If the order was "Waiting for Stock" only for the line
          you close, and everything else is in stock, its pick list is made at
          once. Reopening a line does not bring back its pick list rows: make a
          new pick list from "Create ▾". A closed line shows "Closed" beside its
          item in the Items table. Anyone who may submit sales orders may close
          and reopen lines. "Cancel order" (with a reason) works on a draft or
          an order nothing has gone against, and cancels its pick list too.
          "Duplicate" makes a new draft from the order.
        </p>
        <h3>Advances against the order</h3>
        <p>
          When the customer pays an advance for the order, a submitted order's
          "Create ▾" has "Advance Receipt" (for people who make receipts): it
          opens a new receipt with the order filled in, at the share the order
          asks for (its credit term's part "with the order", or the "Advance %"
          of its export terms), or blank to type. "Open Saved Draft: …" shows
          instead when a draft receipt for the order is already saved. The
          "Advances" box in the right column lists each receipt taken against
          the order, what its invoices adjusted ("adjusted on …") and what is
          left, with "Advance Due", "Received" and "Left To Adjust"; "Advance
          Received" shows once the advance due is in. The sales invoice of the
          order's goods adjusts the advance when it is submitted. If the order
          is closed or cancelled, what is left becomes a plain "On Account"
          advance again.
        </p>
        <h3>Purchase orders for shortages</h3>
        <p>
          Submit also runs the Stock Check (see "Stock Check") for the order's
          items at its branch, with this order now counted in "Reserved". An
          item the branch buys that falls below its safety stock gets a draft
          purchase order to its Preferred Supplier, filled up to "Max To", one
          order per supplier. An item with no Stock Planning line there but
          "Main Fulfilment" Purchase is bought for the shortage only. An item
          the branch gets by transfer gets a draft stock transfer from its
          source branch, one per source, in its sales unit; the box "Stock
          Transfers" counts them. Goods already on order or on the way, drafts
          included, count as "Incoming", so they are not ordered again. The box
          "Shortages Planned on Submit" is a table of each item that is short:
          "Expected Stock" (red when below zero), "Safety Stock", "What Was
          Made" (a link to the draft), "From" (supplier, branch or customer),
          "Qty" and "Due". A material sits under the item it goes into with a
          "↳", one step in per level, and an item where nothing could be made
          gets a red line saying what to set. An order that waits shows a short
          "Waiting for Stock" band with how many items are in stock now; the box "Purchase Orders" counts the drafts made for the
          order. When a draft purchase order has an item with no rate (the
          supplier has no price set for it), a "Rate Missing on Purchase
          Order" band names the supplier and the items, with "Open Purchase
          Order"; that order cannot be submitted until the rate is put in. In "Items", "Expected" shows what the branch will have once its
          orders go out and come in, and "Covered By" shows the draft purchase
          order or "Draft ST" (the stock transfer), "Draft MO" for an item the
          branch manufactures, or "In stock". An item the branch makes gets a
          draft Manufacturing Order (when the company uses Production), with its
          default BOM version and the item's Pack Details, due on the order's
          Delivery Date. It makes up to "Max Stock" when the item has one at the
          branch; it is rounded up to whole steps of "Min Order Qty" when the
          item has one; otherwise it makes the shortage plus the item's
          "Retention Sample Qty". Its materials are then checked the same way: a
          short bought material joins the draft purchase orders, a short made
          one gets its own draft Manufacturing Order, and so on down; the note
          shows them under the item they go into ("material for …"). The drafts
          are not sent: someone in Purchase checks each one and submits it. When
          the order changes, or a draft was cancelled, "Create ▾" then "Purchase
          Orders for Shortages" runs the check again. Cancelling the sales order
          leaves its drafts for you to cancel or keep.
        </p>
      </>
    ),
  },
  {
    id: "pick-lists",
    title: "Pick lists",
    summary:
      "Which bin and batch the stores take a sales order's goods from: made on Submit, changed while open, final once submitted.",
    body: (
      <>
        <p>
          A pick list tells the stores where to take an order's goods from: the
          bin, the batch and how much, item by item. It is made by itself when a
          sales order is submitted. It posts nothing to the books or to stock;
          once it is "Picked", "Create ▾" and "Sales Invoice" bill it, and the
          invoice's Submit moves the goods.
        </p>
        <p>
          The list shows 25 pick lists a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the pick lists, not just this page: dates as they show
          (25-08-2026, 08-2026 or Aug), amounts with or without commas. Click a
          heading to sort by it, again to reverse. Totals add up every entry
          found, on all pages, and Print or Download PDF under "Actions" holds
          them all.
        </p>
        <h3>How the bins and batches are chosen</h3>
        <ul>
          <li>
            Only places in the order's "Despatch From": the area and the racks
            and bins in it, or the whole branch.
          </li>
          <li>Earliest expiry first, then the oldest received.</li>
          <li>
            Where a bin holds numbered packages (the PK numbers from the goods
            receipt), each is taken whole, lowest number first; only the last
            one an item needs is opened. Stock without package numbers shows "No
            package".
          </li>
          <li>
            A batch held back ("Quarantine" or "Rejected") is never picked.
          </li>
          <li>
            Stock on another open or picked pick list is kept aside, so two
            orders never pick the same bags. A package on another list is not
            offered at all.
          </li>
        </ul>
        <p>
          When not enough is found, the list picks what there is and the note at
          the top says "Not all in stock", with what was ordered, found and
          short for each item. The same note shows on the sales order.
        </p>
        <h3>Find the pick lists</h3>
        <p>
          Click "Entry", point at "Sales" and click "Pick List", or click "Open
          Pick List" on the sales order. The list shows "Open" lists first; pick
          "Picked", "Cancelled" or "All" in the box above it. Every column has
          its own "Search" box. Click a list to see it at the right, with "Open"
          and "Print".
        </p>
        <h3>Change an open list</h3>
        <p>
          Click "Edit". Under each item, "Choose packages" lists every free
          package of the item in the Despatch From, 10 rows a page, with
          "Package" (and "Bag 3 of 89"), "Area › Bin", "Batch", "Expiry", "In
          Package" and "Take Qty". The packages the pick rule chose come ticked.
          To take another bag instead, untick one and tick the other. Type in
          "Search package no" to find a bag, and use "Show" (All, Ticked or Not
          ticked), "Bin" and "Batch" to narrow the rows. The tick box in the
          heading ticks or unticks the rows on the page. For a big lot, type the
          first and last number under "Tick range" (for example PK-001836 to
          PK-001915) and click "Tick" or "Untick". "Take Qty" is the whole
          package; type less to take only part of it. Stock with no package
          number shows as a "No package" row with its own "Take Qty". The line
          under the grid adds up the ticks against what was ordered: "Save"
          stays grey while they are more than ordered, or less while free
          packages are still left to tick. Only free packages are listed: not
          Quarantine or Rejected batches, and not packages on another pick list
          or kept for a manufacturing order. Click "Save"; a package taken by
          someone else meanwhile is refused with the reason. "Discard changes"
          leaves the list as it was.
        </p>
        <h3>Pick from another branch</h3>
        <p>
          When the goods are not where the order said, an open list can pick
          from somewhere else. Open "Despatch From" on the list. The picker
          lists every branch that keeps stock, and the areas in each, with how
          many of the order's items each place holds in full ("1 of 1 items ✓");
          the order's own place is marked "(the order's)". Pick one and click
          "Pick again from …": the bins and batches are chosen again by the same
          rule, in that place only, and the tag at the top shows the new place.
          "Pick again" with the list's own place still shown chooses again
          there, taking any stock that came in after the list was made. The
          sales order's "Bill From" and tax do not change; the delivery note
          sends the goods from the pick list's branch. One list takes from one
          branch, and once it is submitted its place is fixed.
        </p>
        <h3>Submit, print and cancel</h3>
        <p>
          When the goods are picked, click "Submit": the list is "Picked" and
          final. When some lines were not checked by "Scan Picking", Submit
          first asks "… lines are not checked" with "Go back", "Scan to Pick"
          and "Submit anyway". "Print ▾" holds "Pick list" and "Download PDF".
          The print is an A4 sheet for the stores: the list's number with its
          barcode, the sales order, customer, Despatch From, delivery date and
          transporter, then the rows bin by bin so the picker walks rack by
          rack. Each bin is printed large with its barcode (the same code as on
          the bin sheets), then the item with its item code, batch and expiry,
          the package number with its barcode (as on the bag label; a bag to
          open says "OPEN: take 4 of 10"), the quantity to pick in the item's
          stock unit ("10 pkt") with the unit just above it in small print under
          it ("0.417 ctn"), a box to tick and a space to write what was picked.
          Anything not found is listed under "Short: not found in stock", and
          the foot has "Picked By", "Checked By" and "Date and Time" lines to
          sign. "Cancel" (with a reason) frees the stock the list kept aside;
          then "Create ▾ › Pick List" on the sales order makes a new one. Files
          go under "Attachments". Who may see or change pick lists: people whose
          role may see or make sales or stock entries. Once a delivery note made
          from the list is submitted, the list is "Delivered".
        </p>
      </>
    ),
  },
  {
    id: "scan-picking",
    title: "Scan picking",
    summary:
      "Check the goods as they are picked: scan the pick list, then each package, unit barcode or bin, on a phone or with a scanner.",
    body: (
      <>
        <p>
          Scan Picking checks that the stores take the right goods. The picker
          scans the pick list, then each bag or box as it comes off the rack,
          and the screen says at once whether it is right. It works on a phone:
          a scanner gun types into the scan box, and on Android phones "📷
          Camera" reads barcodes and QR codes with the phone camera (on other
          phones use a scanner or type the code). Each scan is saved at once, so
          a refresh, or a second picker on another phone, carries on from the
          same place. It moves no stock: the delivery note does.
        </p>
        <h3>Start</h3>
        <p>
          Click "Entry", point at "Sales" and click "Scan Picking". Scan the
          barcode at the top right of the printed pick list into "Scan Pick
          List" (or type its number and press Enter), or tap a list under "Open
          Pick Lists", which shows how far each one has got. On an open pick
          list, "Scan to Pick" opens the same screen.
        </p>
        <h3>Scan the goods</h3>
        <p>
          The lines are shown bin by bin, each with the item, batch, package and
          quantity; "Verified" counts the lines done. Scan into "Scan package,
          item or bin":
        </p>
        <ul>
          <li>
            A package label (PK-…): the line with that package turns green ✓.
            Scanned twice, it says it was already checked.
          </li>
          <li>
            A different bag of the same item and batch, not on another pick
            list: it offers "Use PK-… instead", which puts that bag on the list
            in place of the one listed; the line then shows "Swapped for PK-…".
            "Put it back" leaves the list as it is.
          </li>
          <li>
            An item's unit barcode (the barcode of a unit on the item, such as
            its carton): counts that unit, for example one carton of 24 packets,
            against the item's lines that have no package.
          </li>
          <li>A bin label (LOC-…): jumps to that bin's lines.</li>
          <li>
            Anything else, another item or another batch, shows in red with a
            beep and ticks nothing. It is counted under "Wrong Scans".
          </li>
        </ul>
        <p>
          For goods with no label to scan, click "Tick by Hand…" on the line,
          give the quantity under "Picked By Hand" and click "Save"; the line
          shows "By hand" and the person's name. "Show Done" hides the lines
          already done. "Start Again" clears every tick on an open list.
        </p>
        <h3>Finish</h3>
        <p>
          When every line is checked, click "Submit as Picked": it is the same
          as "Submit" on the pick list. The pick list screen shows each line's
          check in its "Verified" column and the counts in the "Picking Check"
          box. Only an open list can be scanned. Who may scan: people whose role
          may make sales or stock entries.
        </p>
      </>
    ),
  },
  {
    id: "delivery-notes",
    title: "Delivery notes",
    summary:
      "The goods going out to the customer: made by the sales invoice from a picked pick list, takes the stock out of its bins and posts its cost.",
    body: (
      <>
        <p>
          <b>Since 17-12-2026 the delivery note is no longer a step of its own.</b>{" "}
          On a picked pick list click "Create ▾" and "Sales Invoice": the
          invoice makes the delivery note behind it, its "Goods Going Out" box
          holds the note's bins, batches and bags, and the invoice's "Submit"
          sends the goods on the note (same date and transport) before it books
          the sale. "Cancel Invoice" cancels the note with it. Such a note says
          "Made by" its invoice and cannot be changed or submitted on its own
          screen. The menu no longer shows "Delivery Note"; the notes are still
          opened from their invoice, pick list, order and "Connections". What
          follows is how older notes, Bill and Hold and Goods Stay in Place
          notes work.
        </p>
        <p>
          A delivery note is the goods leaving for the customer. It is made from
          a pick list once the list is submitted ("Picked"), and starts with
          every bin, batch and quantity the stores picked. On Submit the goods
          leave their bins and the order counts them as delivered.
        </p>
        <p>
          The list shows 25 delivery notes a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the delivery notes, not just this page: dates as they show
          (25-08-2026, 08-2026 or Aug), amounts with or without commas. Click a
          heading to sort by it, again to reverse. Totals add up every entry
          found, on all pages, and Print or Download PDF under "Actions" holds
          them all.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            On the submitted pick list, or on the sales order, click "Create ▾"
            and "Delivery Note". The note opens as a draft. Doing it again opens
            the same draft.
          </li>
          <li>
            "Customer and Despatch" shows the customer, the "Despatch From", the
            order, "Bill From", "Ship To" and the customer's PO, all from the
            order. Set the "Note Date" (not before the order date).
          </li>
          <li>
            Under "Transport (for the e-way bill)" fill in the "Transporter"
            (from the order; "By Customer" if the customer collects), "Mode",
            "Vehicle No", "Distance (km)", "LR / Docket No", "LR Date",
            "Packages" and "Gross Weight (kg)". The e-way bill is made with the
            sales invoice from these.
          </li>
          <li>
            "Items" shows each line with "Ordered", "Sent Earlier", "Picked",
            "This Note", the order's "Rate" and the "Taxable" value. Click "▸ 1
            bin" (or "2 bins") to open the line's bins: lower "Send" to send
            less, or click "+ Another bin" to send from another bin or batch
            that has the stock free. What is not sent stays pending on the
            order. "Done" folds the bins again. A red ✕ means the line sends
            more than is still to go.
          </li>
          <li>
            When a line sends less than was picked, a "Why Not Sent" box shows
            under it: choose "Truck Full", "Customer Asked Part Now", "Damaged
            at Packing" or "Other" (then type the "Other Reason"). Submit is
            refused without it. The box "What Happens To What Is Not Sent" says
            what comes next: on Submit a new pick list is made for the rest at
            once, already "Picked", holding the same bins, batches and bags, so
            nobody picks them again and it waits for its own delivery note
            (the Warehouse home page shows it under picked lists). The note
            shows "Balance on Pick List …", and the order's "Delivered" box
            shows "Not sent on …: reason" under the line. If the goods went
            back to the rack, use "Pick again" on that list; if the customer
            does not want the rest, use "Close Line" on the order instead.
            Cancelling the first note cancels the balance list (its goods go
            back on the first list); once the balance has gone on its own note,
            cancel that note first.
          </li>
          <li>
            Add the signed challan or photos under "Attachments" (they can also
            be added after Submit).
          </li>
          <li>
            Click "Save" to keep the draft, or "Submit". The page stays open and
            says "Submitted as …" with the date and time.
          </li>
        </ol>
        <h3>Pallet Load</h3>
        <p>
          First choose the bins, batches and package numbers on the item lines,
          as above. Then, in the "Pallet Load" box, put the quantities onto
          pallets: click "+ Add Pallet" (P-01, P-02 …), pick the item and type
          its quantity. The quantity fills with what is still left of that item;
          make it less when the item goes over another pallet too. "+ Add Item
          to P-01" puts a second item on the same pallet. "Remove Pallet" and ✕
          take a pallet or one item off. Type the "Pallet Kg" once (the
          empty pallet's own weight). Cartons, net and gross kg are worked out from the
          item's units (Items › Units: the biggest unit is the carton, with its
          net and gross weight); an item with no weights shows –. The table
          under it shows, for each item, what is "Sent", what is "On Pallets"
          and what is "Left", with a ✓ when all of it is loaded. With pallets,
          "Packages" under Transport is the number of pallets and "Gross Weight
          (kg)" their total. On a draft "Save" keeps the load with the note;
          Submit is refused while an item has more on pallets than the note
          sends. The load posts nothing, so after Submit it can still be changed
          with "Save Pallet Load". Leave the box empty when goods go loose. Bill
          and Hold and Goods Stay in Place notes have no pallets.
        </p>
        <h3>When Submit is refused</h3>
        <p>
          Everything that stops it shows in one popup, each with "Go to line": a
          bin that no longer has the stock (another entry took it since it was
          picked), a batch held back ("Quarantine" or "Rejected"), or a line
          sending more than is pending. If the item group's ledgers are not set,
          the popup lists them with "Set ledgers" (or "Ask to set" for someone
          who may not change masters), as on the goods receipt. The draft is
          kept.
        </p>
        <h3>What it posts</h3>
        <p>
          The "Ledger Posting" box shows, on a draft, what Submit will post and,
          once submitted, what was posted: the cost of the goods by FIFO (oldest
          stock first) is debited to "Goods Delivered but Bills not Made" and
          credited to the item group's "Stock Ledger". It is at cost, not at the
          sale price. The sales invoice later moves the cost to the
          "COGS/Expense Ledger" and books the sale and GST.
        </p>
        <h3>After Submit</h3>
        <p>
          The sales order shows the quantities under "Delivered" and "Pending"
          and turns "Part delivered" or "Delivered"; its "Delivery Notes" box
          counts the notes. For what is still pending, "Create ▾ › Pick List" on
          the order picks it. Each package sent becomes "Used up", or "Part
          used" with what is left in it, so the bin contents and bag counts stay
          true. "Print ▾" holds "Delivery Challan" (items, HSN, quantities,
          values and GST, with the transport), "Packing List" (bins, batches and
          packages, with a "Checked" column; with pallets, first pallet by
          pallet), "Pallet Labels" (one A5 label per pallet) and "Download PDF".
          "Create ▾ › Sales Invoice" makes the note's invoice (see Sales
          invoices); the note then shows "Billed on" with the invoice number. A
          billed note cannot be cancelled until its invoice is cancelled.
          "Cancel Note" (with a reason) puts the goods back in their bins and
          packages, reverses the entries and makes the order's quantities
          pending again; the pick list is "Picked" again.
        </p>
        <h3>Stock never goes below zero</h3>
        <p>
          No entry can take out more than a bin (and batch) holds. The check
          uses the stock on the entry's own date, so a note dated in the past is
          checked against what was there that day, and it may not take goods
          that a later entry already sent out. If it would, Submit is refused
          with "… is already taken by later entries", naming the day the stock
          would run short: date the note later or cancel the later entry first.
          The same holds for purchase returns and for cancelling a receipt. When
          two people submit from the same stock at the same moment, the second
          waits for the first and is then checked against what is left.
        </p>
        <h3>Find the delivery notes</h3>
        <p>
          Click "Entry", point at "Sales" and click "Delivery Note". Pick
          "Draft", "Submitted", "Submitted, Not Billed" (gone out, no sales
          invoice submitted yet), "Cancelled" or "All" in the box above the
          list; every column has its own "Search" box. Click a note to see it at
          the right with "Open" and "Print". Who may see or make delivery notes:
          people whose role may see or make sales or stock entries.
        </p>
        <p>
          A submitted note also shows "Stock Entries": each bin and batch the
          goods left, with the quantity out and the cost it left stock at
          (FIFO), not the selling price.
        </p>
      </>
    ),
  },
  {
    id: "sales-invoices",
    title: "Sales invoices",
    summary:
      "The tax invoice for one or more picked pick lists: sends the goods, books the sale and GST, gives the e-invoice JSON and keeps the e-invoice and e-way bill numbers.",
    body: (
      <>
        <h3>Straight from the pick list (from 17-12-2026)</h3>
        <ol>
          <li>
            On a submitted ("Picked") pick list, or on its sales order, click
            "Create ▾" and "Sales Invoice". The invoice opens as a draft with
            every bin, batch and bag that was picked. Doing it again opens the
            same draft ("Open Saved Draft: Sales Invoice"). The Pending
            Despatch report and the Warehouse home page have "Make Sales
            Invoice" for the same.
          </li>
          <li>
            "Pick Lists" shows the lists on the invoice. "Add Pick Lists" lists
            the customer's other picked lists (and older delivery notes) not
            billed yet, from the same place to the same address on the same
            credit term; "Add" puts one on this invoice, "Remove" takes it off
            and frees it for another invoice.
          </li>
          <li>
            "Goods Going Out" shows each line's "Picked", "Sending" and "Not
            Sent". Click "▸ bins" to send less, or to send from another bin or
            batch that has the stock free. When a line sends less than was
            picked, choose "Why Not Sent" ("Truck Full", "Customer Asked Part
            Now", "Damaged at Packing" or "Other"). Fill in "Packages" and
            "Gross Weight (kg)". "Save" brings the quantities to "Items".
          </li>
          <li>
            "Transport (for the e-way bill)" is filled in on the invoice only.
          </li>
          <li>
            "Submit" first checks the goods (bins still holding the bags, no
            negative stock, ledgers set); anything wrong shows in a popup with
            "Go to line" and nothing is posted. Then it makes the Delivery Note
            (its number from the DC series, the invoice's date) which takes the
            goods out of their bins at FIFO cost, marks the bags used up and
            makes a picked pick list for anything not sent, and then books the
            sale. "Ledger Posting" on the draft shows the cost going from stock
            to Cost of Goods Sold, worked out by FIFO now.
          </li>
          <li>
            "Cancel Invoice" also cancels its delivery note: the goods go back
            to their bins and bags and the pick list is "Picked" again, ready
            for a new invoice. It is refused while the balance of what was not
            sent has gone out on another invoice.
          </li>
        </ol>
        <p>
          A sales invoice is the tax invoice for the goods on one or more
          submitted delivery notes of a customer, so several despatches can go
          on one invoice and one e-invoice. Its quantities are what the notes
          sent; its rates, charges and credit term are the sales order's and
          cannot be changed on the invoice. On Submit it gets its number from
          the "Sales invoice" series of the "Bill From" branch and books the
          sale.
        </p>
        <p>
          The list shows 25 invoices a page, newest first, with the page buttons
          under it. The "Search" box above each heading looks through all the
          invoices, not just this page: dates as they show (25-08-2026, 08-2026
          or Aug), amounts with or without commas. Click a heading to sort by
          it, again to reverse. Totals add up every entry found, on all pages,
          and Print or Download PDF under "Actions" holds them all.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            On the submitted delivery note click "Create ▾" and "Sales Invoice".
            The invoice opens as a draft. Doing it again opens the same draft.
          </li>
          <li>
            "Customer and Billing" shows the customer and GSTIN, "Bill From",
            "Place of Supply", "Bill To", "Ship To", the customer's PO and the
            salesman, from the order and the note. Set the "Invoice Date" (not
            before the delivery note's date).
          </li>
          <li>
            "Delivery Notes" lists the notes on the invoice. To bill more of the
            customer's notes on it, click "Add Delivery Notes": it lists the
            customer's other notes not billed yet that go from the same place to
            the same address on the same credit term; click "Add" on each, and
            "Done". "Remove" takes a note off again (one must stay). Adding or
            removing a note saves the draft.
          </li>
          <li>
            "Payment" shows the "Credit Term" from the order and the due dates,
            which split the total by the term, counted from the invoice date.
          </li>
          <li>
            "Items" lists the notes' lines with "Qty", "Unit", "Rate",
            "Taxable", "GST %", "GST" and "Amount", at the order's rates. With
            several notes each line names its note under the item.
          </li>
          <li>
            "Charges" has the order's charges (freight, packing) on the order's
            first invoice. A "% of items" or "Per unit" charge counts what is
            billed on this invoice.
          </li>
          <li>
            "Transport (for the e-way bill)" comes from the delivery note:
            "Transporter", "Mode", "Vehicle No", "Distance (km)", "LR / Docket
            No" and "LR Date".
          </li>
          <li>
            The "Totals" panel on the right shows the taxable value, CGST and
            SGST (same state) or IGST (another state), the round off and the
            total. Add files under "Attachments", at the top of the right
            column.
          </li>
          <li>
            Click "Save" to keep the draft, or "Submit". The page stays open and
            says "Submitted as …" with the date and time.
          </li>
        </ol>
        <h3>When Submit is refused</h3>
        <p>
          If an item group has no "Sales Ledger" (or "COGS/Expense Ledger") for
          the company, a popup lists the groups with the lines and charges that
          need them, with "Set ledgers" (it opens the item group at its
          "Accounts" box) or "Ask to set" for someone who may not change
          masters. The draft is kept.
        </p>
        <h3>What it posts</h3>
        <p>
          The "Ledger Posting" box shows, on a draft, what Submit will post and,
          once submitted, what was posted: the customer is debited with the
          total; each item group's "Sales Ledger" is credited with its items and
          charges (its "Services Sales Ledger", when set, with those whose item
          is a Service); "Output CGST" and "Output SGST" (or "Output IGST") with the
          tax; "Round Off" with the rounding to the rupee. The cost the delivery
          note set aside in "Goods Delivered but Bills not Made" moves to the
          item group's "COGS/Expense Ledger".
        </p>
        <h3>Advance Against Order</h3>
        <p>
          The "Advance Against Order" box shows the advances received against
          the sales orders of the invoice's goods (see "Receipts"), each with
          what is "Left" of it. On a draft, "Adjust Now ₹" starts at all that is
          left, up to the invoice total, and can be lowered (0 means not now).
          Submit adjusts it: nothing more is posted, because the advance was
          credited to the customer when it came in, but the invoice is settled
          by it, so Accounts Receivable and the receipt form show only what is
          "Still To Receive". The Tax Invoice print shows "Less advance received
          …" and "Balance to Pay" under the totals, and its UPI QR asks for that
          balance. A foreign currency advance is adjusted in its currency; the
          difference between its rate and the invoice's goes to "Exchange Gain
          or Loss" with the invoice. Cancelling the invoice frees the advance
          again; or the Owner clicks "Cancel adjustment" under it on the
          submitted invoice, which frees that advance and makes the invoice due
          again by that much without posting anything (refused when receipts
          already settle the invoice, or when the adjustment posted an exchange
          difference: then cancel the invoice). The box also says when the
          customer has money "On Account" for no particular order: set that off
          from Accounts Receivable.
        </p>
        <h3>e-Invoice and e-Way Bill</h3>
        <p>
          A submitted invoice has the "e-Invoice and e-Way Bill" box at the top.
          Once the Owner has saved the portal login for the billing GSTIN (Admin
          › "GST Portal Access"), MyERP makes them on the GST portal itself:
          click "Make e-Invoice and e-Way Bill" (or "Make e-Invoice Only" when
          the goods need no e-way bill yet). The IRN, "Ack No", signed QR code,
          "e-Way Bill No" and "Valid Until" fill in, and the portal's e-way bill
          PDF and e-invoice PDF are kept in "Attachments", "Added By" "GST
          Portal". The e-way bill needs the transporter or the vehicle number
          first ("Update Shipment"). Made it on the portal yourself? Click
          "Fetch from Portal": the portal gives back an e-invoice by its invoice
          number and date for about 2 days after it was made, and an e-way bill
          by its number at any time. "Refresh from Portal" reads the e-way
          bill's validity again and replaces its PDF. If a PDF could not be had,
          the box says so; click "Refresh from Portal" a little later.
        </p>
        <p>
          Changing the vehicle on the way: click "Update Shipment", change the
          "Vehicle No" (or LR), and in "e-Way Bill on the Portal (Part B)" pick
          the "Reason", type a "Remark" and the place the goods are at, then
          "Save Shipment". The portal gets the new vehicle and a new e-way bill
          PDF is added to "Attachments" (the earlier copy stays). A new
          "Transporter" goes to the portal too, by its GSTIN (the Transporter
          ID; give it on the transporter's record), after the vehicle: once a
          transporter is set on the e-way bill, only that transporter can change
          the vehicle there. Untick "Also change the vehicle, LR and
          transporter…" to change only this invoice. "Extend Validity" gives the
          e-way bill more days; the portal allows it only in the 8 hours before
          or after it runs out, and asks for the reason, the place and PIN code
          where the goods are and the distance still to go. "Cancel e-Way Bill"
          and "Cancel e-Invoice" (red) show for 24 hours after making them, the
          portal's limit; cancel the e-way bill first, then the e-invoice, then
          the invoice itself with "Cancel Invoice". After 24 hours make a Credit
          Note instead. When the portal is down, use "More ▾": "Download
          e-Invoice JSON" and "Enter Portal Numbers" work as below.
        </p>
        <p>
          Without a portal login, for a registered customer (or an SEZ or an
          export) click "Download e-Invoice JSON" and upload the file on the
          government e-invoice portal; with the transport details filled in, the
          portal makes the e-way bill with it. Then click "Enter Portal Numbers"
          and either click "Read Portal File" and pick the JSON file the portal
          gives back (it fills everything below), or type the "IRN", "Ack No",
          "Ack Date", the "Signed QR Code" (paste it), the "e-Way Bill No",
          "e-Way Bill Date" and "Valid Until"; click "Save". The signed QR code
          prints at the top right of the invoice; until it is in, that place
          says the QR code prints there once the IRN is entered. The portal
          makes the e-way bill with the e-invoice only for goods.
        </p>
        <h3>Job work: invoice on the SAC, challan on the HSN</h3>
        <p>
          When we pack a customer&apos;s own goods, the item is a service that
          keeps stock, with the SAC as its "HSN/SAC Code" and the goods code as
          its "Delivery HSN" (Masters › Items). Such an invoice has the box
          "Job Work Goods and e-Way Bill". Pick its "Sub-type"
          while making the invoice: it starts blank and Submit is refused
          until it is picked ("Go to field" in the message takes you there).
          "Supply" makes the e-way bill on the Tax Invoice (the invoice&apos;s
          number and date); "Job Work" or "Others (Job Work Returns)" make it
          on the Delivery Challan (the challan&apos;s number and date). After
          Submit it is fixed.
        </p>
        <p>
          One Submit gives two papers. The invoice and the e-invoice carry the
          SAC and the GST on our charge. The goods go back on the Delivery
          Challan that Submit makes: each line under the item&apos;s "Delivery
          Description" (or its name) and "Delivery HSN", with the quantity, our
          charge as the "Value ₹" and "Nil (job work)" as the tax. "Print ▾" ›
          "Tax Invoice" prints the invoice and then the delivery challan in one
          PDF ("3 copies": each copy followed by the challan); "Delivery
          Challan (goods, job work)" prints the challan alone.
        </p>
        <p>
          The portal makes no e-way bill for a service, so these goods get
          their own: Outward, the picked sub-type, under the "Delivery HSN" and
          "Delivery Description", with our charge and its GST as the values and
          the transport from the invoice. With the portal login set up, click
          "Make e-Way Bill" in "e-Invoice and e-Way Bill"; its PDF goes to
          Attachments. Without it, click "Download e-Way Bill JSON", upload it
          on the e-way bill portal ("Generate Bulk"), then "Enter Portal
          Numbers" and type the e-way bill number, or "Read Portal File".
          "Update Shipment" (Part B), "Extend Validity" and "Cancel e-Way Bill"
          work as for goods, and the "E-invoice and E-way Bill Status" report
          lists these invoices as needing an e-way bill.
        </p>
        <h3>Export Details and shipping bill</h3>
        <p>
          An overseas customer's invoice carries no GST (export under LUT) and
          has an "Export Details" box. Fill in the "Currency" (its 3-letter
          code, as USD), the "Rate ₹" (the exchange rate: the customs notified rate
          on the invoice date) and the "Loading Port" (its code, as INCCU1): Submit
          needs all three. "Terms", "Discharge Port", "Freight" and
          "Insurance" (in the invoice currency) are optional. The box shows the
          "Invoice Value" in that currency and the "FOB": the invoice value less
          freight and insurance, in the currency and in rupees. The "Items" box
          then shows each line's FOB, its share by value, and the advance and
          EPCG licences the sales order put the line under. Click "Save Export
          Details"; these post nothing, so they can be changed after Submit too
          ("Change").
        </p>
        <p>
          After Submit, click "Type Shipping Bill" and give the "SB No"
          (the shipping bill number, digits only) and "SB Date". Only then does the export
          count on the licences: the "Exports Counted On Licences" box shows,
          for each advance licence Export S.No, the quantity and FOB counted,
          and for the EPCG licence the FOB. Until the shipping bill is typed the
          same box shows what will count, and the licence pages still show the
          quantity as on order. Cancelling the invoice takes the export off the
          licences again. The currency, port and shipping bill also go into the
          e-invoice JSON.
        </p>
        <h3>Shipment details and the export prints</h3>
        <p>
          An invoice made from an order in the customer's currency starts in
          that currency, with the order's port of loading, port of discharge
          and term. Typing the "Exchange Rate ₹" (the customs rate) prices its
          lines again: the rate in the currency times the customs rate. The
          currency must stay the order's, and once submitted the rate cannot
          change.
        </p>
        <p>
          The same box takes the shipment: "Pre-Carriage By", "Place Of
          Receipt", "Vessel / Flight", "Voyage", "Container No", "Container
          Size", "Seal No", "Stuffing", "Booking No", "Bill Of Lading No" and
          "Bill Of Lading Date". Like the rest of the box they post nothing and
          can be filled after Submit.
        </p>
        <p>
          "Print ▾" then has two more layouts, both in the aligned export form
          (the boxes carry no numbers): "Export Invoice", the invoice for customs and GST
          (our GSTIN, IRN and QR code, the LUT sentence with its ARN from Company
          › Certificates, AD code, shipping bill, exchange rate, licences under
          each line, the rupee value of each line, FOB in the currency and in
          rupees), and "Commercial Invoice (for the buyer)" (their item codes,
          batch and best before date, what the price includes, and where to
          pay; none of the Indian tax details). Each product is one line with its
          batches under it; packages and carton numbers come from the unit just
          above the stock unit, and the shipping marks from the customer's
          "Export" box. When the lines run past the first page, the page ends
          "Carried forward" and the next starts "Brought forward"; the totals,
          the LUT sentence and the signature are on the last page.
        </p>
        <h3>Shipping Instructions and the bank letter</h3>
        <p>
          The "Shipment" box also takes "Customs Agent" and "Freight Forwarder"
          (only suppliers ticked so under Exports in Parties), the vessel's
          "Cut-Off", and, for the bank, "Advance Received" with its "Advance
          Date" and "Advance Bank Reference" (the IRM number), and the "LC No"
          when the buyer pays by letter of credit.
        </p>
        <p>
          "Print ▾ › Shipping Instructions (to the customs agent)" gives the
          agent everything for the shipping bill (IEC, GSTIN, AD code, LUT,
          invoice value, freight and insurance, FOB, nature of payment, RoDTEP)
          and, per line, which advance licence and S.No takes how much, what
          goes on a free shipping bill and the EPCG licence; then the bill of
          lading wording (consignee and notify from the customer's Export box,
          freight prepaid or collect from the term, container, seal and the
          description with marks) and the documents enclosed.
        </p>
        <p>
          When the customer pays D/P, D/A or by LC, "Print ▾ › Bank Letter and
          Bill of Exchange" gives the covering letter to our bank (the buyer's
          bank, the documents with originals and copies, the bill amount less
          the advance, and the e-BRC note) and, on page 2, the FIRST and SECOND
          of exchange. It is not offered for full advance or open account.
        </p>
        <h3>Pallet Load on the invoice</h3>
        <p>
          The "Pallet Load" box on the invoice says how the goods are packed
          into the truck or container. It posts nothing, so it can be filled and
          changed after Submit too; it keeps its own "Save Pallet Load" button.
          Pick the "Load Type": "Palletised" (pallets P-01, P-02 …, with the
          empty "Pallet Weight Kg" added to each pallet's gross and a size per
          pallet) or "Loose" (loading lines L-01, L-02 …, L-01 being the first
          stack inside the container).
        </p>
        <p>
          "+ Add Pallet" (or "+ Add Loading Line"), then pick the item and its
          batch: the quantity fills with what is still left of that batch, in
          the item's stock unit. One item or batch may spread over several
          pallets, and "+ Add Item to …" puts more on the same pallet. Cartons,
          net and gross kg come from the item's units (Items › Units). After
          saving, cartons are numbered 1, 2, 3 … in pallet order ("Carton
          Nos"); the export invoice then shows these numbers against each line.
          The table under it shows, per item, what is going out, what is loaded
          and what is left. Saving refuses more than goes out of an item or a
          batch, and so does Submit if the lines were changed after loading.
        </p>
        <p>
          "Print ▾" then gives "Pallet Labels (A5, one per pallet)" for any
          invoice, and for exports "Packing List (by pallet)" (each pallet with
          its carton numbers, items, batches and best before dates, its own
          total, then item and batch totals) and "Unloading Sheet (for the
          buyer)" (pallets in the order they come out of the container, the
          last loaded first, with a "Received" tick box for each). The labels
          carry the customer's shipping marks with that pallet's carton numbers.
        </p>
        <p>
          When declarations apply to an export invoice (see "Export
          declarations"), "Print ▾" also lists each one as "Declaration: …",
          and "Declarations (all …)" prints them together.
        </p>
        <h3>Transport and Shipment</h3>
        <p>
          Shipments are entered on the invoice itself; there is no separate
          Shipments screen. The "Transport and Shipment" box holds the
          "Transporter" ("By Customer" if the customer collects), "Mode",
          "Vehicle No", "Distance (km)", "LR No" (the LR or docket number), "LR
          Date", "Sent On" (the day the goods left), "Freight" ("Prepaid" or "To
          Pay") and "Charged ₹" (what the transporter charges; it is
          filled from the transporter's API where the API gives it, else typed).
          None of these post anything, so after Submit "Update Shipment" changes
          them and "Save Shipment" keeps them. Until the portal is linked, make
          a transport change on the e-way bill portal too.
        </p>
        <p>
          The "Notes" box holds a "Note" for your own people; it is not printed.
        </p>
        <p>
          Once an invoice has a transporter and an "LR / Docket No", MyERP
          tracks that docket. The "Tracking" part of the box shows its "Status",
          "Last Place", "Expected Delivery", "Last Update", who updated it, and
          every status so far, newest first. Two invoices sent on one docket
          share the tracking ("Same Docket On" names the other). A transporter
          of the central list gives a "Track on the transporter's website ↗"
          link. Changing the docket starts the tracking afresh; cancelling the
          invoice drops it.
        </p>
        <p>
          A transporter whose API is connected (its login saved under "Masters",
          "Transporters") is asked once a day, from 7 am, about every docket not
          yet delivered, and its answers fill the tracking by themselves. For
          any other transporter, click "Add Status", pick the "Status", "When"
          and "Place", copy what the transporter said into "Remarks" ("Received
          By" for "Delivered"), and click "Save Status". Statuses are never
          changed or removed: if one was wrong, add the right one with a later
          time. "Delivery failed", "Held", "Returning to us (RTO)", "Lost or
          damaged", a date past the expected delivery, no pick-up by the evening
          after booking, or no movement for 3 days show in red as "Needs
          attention".
        </p>
        <h3>Despatch on the list</h3>
        <Fields
          rows={[
            [
              "Not Shipped",
              'Submitted invoices with no docket and no "Sent On" yet.',
            ],
            [
              "Shipped, Not Delivered",
              "Submitted invoices whose docket is on its way.",
            ],
            [
              "Needs Attention",
              'Dockets "Delivery failed", "Held", "Returning to us (RTO)" or "Lost or damaged".',
            ],
            ["Delivered", "Dockets the transporter has delivered."],
          ]}
        />
        <p>
          The list shows "Docket No" and "Tracking" (the status and the last
          place); "Transporter", "Dispatched", "Last Update" and "Freight ₹" can
          be added with "Choose Columns…". Each can be searched and sorted. The
          heading says when tracking was last updated and which transporters are
          connected. "Refresh Tracking Now" under "Actions" asks the connected
          transporters straight away instead of waiting for the next morning.
          Pick an invoice and click "Update Shipment" to open it with its
          shipment box ready to fill.
        </p>
        <h3>After Submit</h3>
        <p>
          The delivery note shows "Billed on" with the invoice. The print shows
          our "Bill From" address with GSTIN and FSSAI, the customer's address
          with GSTIN, FSSAI and contact, the ship-to address, and the terms and
          conditions of the sales order (else the customer's or the company's
          default sales terms). The tax invoice fits on one page: the details
          ("Place of Supply", "Reverse Charge", "Due Date", "Credit Term", "Your
          PO", "Salesman", "Transport", "Vehicle / LR", "e-Way Bill" and "IRN"
          with its Ack) sit side by side in three columns, and the e-invoice QR
          code is beside the title. Each item shows its quantity in the stock
          unit with the next unit up under it ("240 Nos", "10 Case"), its rate
          per stock unit, and under the item its batch, expiry and the packages
          sent. The bank account and UPI QR code to pay into (set under
          "Company" › "Printing") sit beside the totals, with the signature
          under the totals and the terms in two columns. "Print ▾" holds "Tax
          Invoice (Original for Recipient)", "Tax Invoice (3 copies: Original,
          Duplicate, Triplicate)", "e-Way Bill" and "Download PDF". "Create ▾"
          holds "Credit Note" (see "Credit notes"); the receipt comes later. On
          the right, "Credit Notes" lists the notes made against the invoice.
          "Cancel Invoice" (with a reason) reverses the entries; its delivery
          notes can then be billed again. An invoice with a submitted credit
          note cannot be cancelled until the note is. If the e-invoice was made,
          cancel it on the portal too (allowed within 24 hours).
        </p>
        <h3>Envelope label</h3>
        <p>
          To post the invoice to the customer, "Print ▾" › "Envelope Label
          (billing address)" prints one 100 × 50 mm sticker with the customer's
          name and the invoice's billing address; "Envelope Label (despatch
          address)" prints the ship-to address instead (the billing address when
          the invoice has no other). The city and PIN code are in bold, with the
          state, and the country in capitals for a customer abroad. "Kind Attn:"
          names the customer's contact ticked for "Accounting" on the billing
          label, or for "Shipping" on the despatch label, else the primary
          contact, with designation and phone; with no contact the line is left
          out. A small "From:" line at the bottom gives our billing address and
          the invoice number. Load 100 × 50 mm labels in the label printer, or
          set the paper size to 100 × 50 mm when printing.
        </p>
        <h3>Find the sales invoices</h3>
        <p>
          Click "Entry", point at "Sales" and click "Sales Invoice". Pick
          "Draft", "Submitted", "Cancelled" or "All" in the box above the list;
          every column has its own "Search" box, and "e-Invoice" shows "Pending"
          for an invoice still to be uploaded. Click an invoice to see it at the
          right with "Open" and "Print". Who may see or make sales invoices:
          people whose role may see or make sales entries.
        </p>
        <h3>Goods kept for the customer (Bill and Hold)</h3>
        <p>
          An invoice for goods we keep for the customer opens "Email Customer"
          when it is submitted, shows "Not mailed yet" until the mail is sent,
          and has "Held Stock Statement" under "Print ▾". See "Bill and Hold".
        </p>
        <p>
          An invoice moves no stock itself: its "Stock Entries" box names the
          delivery note the goods went out on, with the quantity and cost, as a
          link to it.
        </p>
      </>
    ),
  },
  {
    id: "material-requests",
    title: "Material requests to customers",
    summary:
      "Asking a customer for their own goods (Customer Provided items) that job work for their order needs and we do not hold.",
    body: (
      <>
        <p>
          When we make goods as job work for a customer, the Bill of Materials
          uses their own goods: their tea, their printed tins or pouches (items
          whose "Main Fulfilment" is "Customer Provided", with that customer set
          on the item). If those goods are not with us, the customer must send
          them. A Material Request to Customer lists what to send, how much, by
          when and where. Nothing goes into the books.
        </p>
        <p>
          <b>Made on Submit of the Sales Order.</b> When a Sales Order's
          "Submit" makes draft Manufacturing Orders, their materials are
          checked. A short material of the customer's own is put on a draft
          Material Request to that customer: one request per customer per order.
          A material needed by several products on the order is one line with
          the total; its "For" column shows each Manufacturing Order and how
          much of the total it needs. The order's "Shortages Planned on Submit"
          box links the draft. Quantities are in the item's stock unit and are
          only what is short (the Manufacturing Order already holds the Bill of
          Materials' loss % and any retention samples). "Needed By" is the day
          before the earliest Manufacturing Order is due, and never before
          today. The "Request" box has "Customer" and "Request Date" on the
          first line, with "Deliver To" and "Needed By" under them. "Notes" are
          for your own people and are not mailed to the customer.
        </p>
        <p>
          <b>Nothing is mailed by itself.</b> Open the draft (Entry › Sales ›
          "Material Request to Customer", or the link on the Sales Order), press
          "Edit" to change quantities, add another of the customer's own items
          or remove a line, then press "Submit". The request gets its number and
          the "Email Customer" box opens, filled in:
        </p>
        <ul>
          <li>
            "To" is whom the order's mails go to (else the customer's main
            contact); "CC" holds the store's email, the salesman and you.
          </li>
          <li>
            The mail lists each item with the customer's own item code and our
            item code, and the quantity.
          </li>
          <li>
            "Send to" gives our company name, the "Deliver To" branch's address,
            GSTIN, and the receiving person with their phone, from the Branch
            master ("Contact Person", "Phone"). Fill those in once on each
            branch. The customer is asked to send a delivery challan quoting the
            request number and our item codes, and an e-way bill where needed.
          </li>
          <li>
            The request goes as a PDF ("Print ▾" shows the same one). Change the
            words if needed and press "Send". The request then shows when it was
            mailed and to whom; "Email Customer" can send it again as a
            reminder.
          </li>
        </ul>
        <p>
          A request can also be made by hand with "New" on the list: pick the
          customer (only customers who have their own items with us are
          offered), the branch the goods are to come to, and their items. A
          draft can be deleted ("Delete Draft"); a submitted one is cancelled
          with a reason ("Cancel Request"). Cancelling a Sales Order deletes its
          draft requests.
        </p>
        <p>
          The list shows 25 requests a page, newest first, with a "Search" box
          above each heading; "Show" picks Open, Drafts, Submitted, Received,
          Cancelled or All. Each request has the "Attachments" box (for the
          customer's reply or challan) and the "Connections" box, which links
          the Sales Order, its Manufacturing Orders and the Stock Receipts
          against it.
        </p>
        <p>
          <b>When the goods come.</b> On a submitted request, "Create ▾" ›
          "Stock Receipt (their goods in)" opens a new Stock Receipt for the
          customer with "Request" already picked and the pending items
          on its lines (or "Open Saved Draft: Stock Receipt" if one is already
          saved). Give the bins and bags and press "Submit". Each line's
          "Received" adds up the submitted receipts against the request, in the
          item's stock unit, and "Pending" shows what is still to come; the
          customer may send it in several lots. When every line has come in, the
          request shows "Received". Cancelling a receipt puts its goods back on
          "Pending". A request with goods received against it cannot be
          cancelled.
        </p>
      </>
    ),
  },
  {
    id: "credit-notes",
    title: "Credit notes",
    summary:
      "A GST credit note against a sales invoice: goods coming back, goods not coming back, or a rate difference.",
    body: (
      <>
        <p>
          A credit note lowers what a customer owes on a sales invoice, with its
          GST. It has one of three types, picked under "Type":
        </p>
        <p>
          The list shows 25 credit notes a page, newest first, with the page
          buttons under it. The "Search" box above each heading looks through
          all the credit notes, not just this page: dates as they show
          (25-08-2026, 08-2026 or Aug), amounts with or without commas. Click a
          heading to sort by it, again to reverse. Totals add up every entry
          found, on all pages, and Print or Download PDF under "Actions" holds
          them all.
        </p>
        <ul>
          <li>
            "Sales Return – goods come back": the customer sends goods back.
            They go back into stock, in the same batch they went out in, into
            the bin you pick, at the cost they left at.
          </li>
          <li>
            "Sales Return – goods not coming back": the customer keeps or
            destroys the goods (damaged, short received) and is credited as for
            a return. No stock moves.
          </li>
          <li>
            "Rate Difference": the customer is charged a lower rate on what was
            billed. No stock moves.
          </li>
        </ul>
        <p>
          All three take the rate, GST and place of supply from the invoice and
          share one number series ("Credit note" in the company's numbering), as
          GST needs.
        </p>
        <h3>Make one</h3>
        <ol>
          <li>
            On the submitted sales invoice click "Create ▾" and "Credit Note".
            The credit note opens as a draft. While a draft is open for that
            invoice, doing it again opens the same draft.
          </li>
          <li>
            In "Credit Note Details" pick the "Type". Changing it shows "Change
            Type", which starts the lines again from the invoice. Set the
            "Note Date" (not before the invoice), the "Reason", and if you
            like "Their Ref" (the customer's return or debit note number) and
            "Remarks".
          </li>
          <li>
            For a sales return, "Items" lists every invoice line with "Billed"
            and "Already Returned"; type the "Return Qty". For goods that come
            back there is one line per batch that went out, and "Into Bin" (from
            the bin it went out of; pick another, such as a returns bin, if you
            like). The quantity cannot be more than went out less what earlier
            credit notes returned.
          </li>
          <li>
            When the goods went out in numbered bags, the line opens "Bags
            coming back": "+ Add bag", pick the "Bag Back" and the "Qty Back".
            Only the bags that went to this customer on this invoice are offered
            (GST: goods come back against the invoice they went on), each up to
            what went out in it; any other bag is refused. A bag keeps its
            number, so its label stays good, and a part-used bag comes back with
            less in it. The line's "Return Qty" is the total of its bags. On
            Submit the bags are back in stock in the "Into Bin"; "Cancel" takes
            them out again.
          </li>
          <li>
            For a rate difference, "Items" lists the "Billed Qty" (less what was
            returned) and the "Bill Rate ₹"; type the "Correct Rate ₹". "Less /
            Unit ₹" shows the difference. A higher rate is refused: that needs a
            supplementary invoice.
          </li>
          <li>
            The "Totals" panel on the right shows the taxable value, GST, round
            off and total. Add files (photo of damaged goods, the customer's
            mail) under "Attachments".
          </li>
          <li>
            Click "Save" to keep the draft, or "Submit". Lines left at 0 (or at
            the bill rate) are dropped on Submit. The page stays open and says
            "Submitted as …" with the date and time.
          </li>
        </ol>
        <h3>What it posts</h3>
        <p>
          The "Ledger Posting" box shows what Submit will post on a draft, and
          what was posted once submitted. Every type debits each item group's
          "Sales Ledger" with the taxable value and "Output CGST" and "Output
          SGST" (or "Output IGST") with the tax, and credits the customer with
          the total; "Round Off" takes the rounding to the rupee. For goods that
          come back it also debits the item group's "Stock Ledger" and credits
          its "COGS/Expense Ledger" with the cost they left at. For goods not
          coming back, their cost stays in Cost of Goods Sold. If an item group
          has no ledger set, Submit shows the usual popup with "Set ledgers" or
          "Ask to set"; the draft is kept.
        </p>
        <p>
          "Invoice Due After This Note" shows the invoice's due dates less its
          credit notes, taken off the latest due date first. A return does not
          change the sales order's delivered quantity: if the customer wants the
          goods again, send them on a new delivery.
        </p>
        <h3>e-Invoice</h3>
        <p>
          A credit note to a registered customer needs an e-invoice, as the
          invoice did. After Submit, click "Download e-Invoice JSON" in the
          "e-Invoice" box and upload it on the e-invoice portal. Then click
          "Enter Portal Numbers" and either "Read Portal File" (pick the JSON
          the portal gives back) or type the "IRN", "Ack No", "Ack Date" and
          "Signed QR"; click "Save". The QR code prints on the credit note.
          No e-way bill is made for a credit note.
        </p>
        <h3>After Submit</h3>
        <p>
          "Print ▾" holds "Credit Note" (the GST credit note to send to the
          customer) and "Download PDF". The print shows the "Customer" and
          "Issued From" boxes, plus "Goods Returned To" with our store when the
          goods come back. The details ("Place of Supply", "Reverse Charge",
          "Against Invoice", "Type", "Reason", "Your Ref" and "IRN" with its
          Ack) sit side by side in three columns. Each item shows its quantity
          in the stock unit with the next unit up under it and its rate per
          stock unit; a returned item shows its batch and expiry under it, and a
          rate difference reads "Billed at 95.00, now 91.50 a Nos: credit 3.50 a
          Nos". "Create ▾" will hold the refund payment once it is built.
          "Cancel Credit Note" (with a reason) reverses the entries, and takes
          goods that came back out of stock again. If the e-invoice was made,
          cancel it on the portal too.
        </p>
        <h3>Find the credit notes</h3>
        <p>
          Click "Entry", point at "Sales" and click "Credit Note". Pick "Draft",
          "Submitted", "Cancelled" or "All" in the box above the list; every
          column has its own "Search" box. Click a credit note to see it at the
          right with "Open" and "Print". Who may see or make credit notes:
          people whose role may see or make sales entries.
        </p>
        <p>
          A credit note for goods coming back also shows "Stock Entries": each
          bin and batch they went into, with quantity, rate and value.
        </p>
      </>
    ),
  },
  {
    id: "stock-reports",
    title: "Stock reports",
    summary:
      "What is in stock on any day, by item, opened down to batch and bin, every move of one item in and out, and what each batch cost.",
    body: (
      <>
        <h3>
          A customer's items: Customer Item Stock Report and Customer Item
          Summary
        </h3>
        <p>
          These two reports are for one customer's items, in all group companies
          together: their white-label packs (marked with "Stock Report Customer"
          on the item, see "Items") and their own goods held with us ("Customer
          Provided" items, by their "Customer"). Pick the "Customer" at the top;
          "Customer Item Code" is the customer's own code for the item, from the
          item's "Customer and supplier names". Both are grouped by Item Group,
          and "Actions" prints them, downloads the PDF or exports them to Excel.
        </p>
        <ul>
          <li>
            "Customer Item Stock Report" shows the stock "As On" a day, one line
            per item and batch: "Item Code", "Item Name", "Customer Item Code",
            "Item Group", "Batch No", "Qty" and "Unit". Click a batch for its
            Batch Trace.
          </li>
          <li>
            "Customer Item Summary" shows, for a period ("From" and "To"),
            "Opening Stock", "Inwards", "Outwards" and "Closing Stock" of each
            item. Transfers between our own stores and branches, ex-bond moves
            and Goods Stay in Place sales between group companies are left out
            of "Inwards" and "Outwards", and an entry cancelled in the same
            period counts nothing. Click an Inwards or Outwards figure for the
            item's Stock Ledger.
          </li>
        </ul>
        <p>
          Click "Reports" in the top menu and point at "Stock". The reports
          there show the company picked at the top right and read straight from
          the stock ledger, so they always agree with the submitted entries.
          Anyone whose role may see stock can open them. Each has the "Actions
          ▾" button with "Print" and "Download PDF". "Batch Traceability" in the
          same menu opens the Batches list, where "Trace" on a batch shows where
          it came from, where it is and where it went (see "Batch Trace").
        </p>
        <h3>Stock Summary</h3>
        <ul>
          <li>
            "As On" is the day the stock is counted at the end of; it starts at
            today.
          </li>
          <li>
            "Company" (shown when you work in more than one company) picks
            whose stock you see. It starts at the company chosen at the top
            right. Pick "All Companies" to add up the stock of every company you
            may work in: each item's line totals all of them, and on its batch
            and bin lines the "Warehouse" starts with the company's short name,
            such as "AOL · Sankrail-2". Pick one company to see only its stock.
            With "All Companies", an item's "Value ₹" opens its lines when the
            item is in more than one company, since each Stock Ledger belongs to
            one company; the batch lines still open their own Stock Ledger.
            Print, PDF, Excel and "Schedule Email…" follow the choice.
          </li>
          <li>
            "Origin" and "Certification" keep only the items of one origin
            (Assam, Darjeeling, Not Applicable…) or with one certification
            ticked (NPOP Organic, Fairtrade…), as set on each item (see the
            chapter "Origins and Certifications"). "All Origins" and "All
            Certifications" show every item. Print, PDF, Excel and "Schedule
            Email…" follow them too.
          </li>
          <li>
            Each item has one line with its totals over all its batches,
            warehouses and bins: "Item No", "Item Name", "Item Group", "Brand",
            "Origin", "Unit", "Quantity", "Rate ₹" (the average cost) and "Value ₹". When
            the item is in one batch and one bin, its "Batch", "Warehouse" and
            "Bin" show on that line; otherwise they say in grey how many there
            are, such as "3 batches".
          </li>
          <li>
            When "As On" is today, two more columns follow "Quantity": "Held"
            is what is picked or chosen for a manufacturing order (draft or
            open) or a sales pick list and not yet issued or delivered, and
            "Free" is the quantity less what is held, the stock that can still
            be promised. Open an item and each held batch has an amber line
            under it, "Held for …", naming each order or pick list (click it to
            open it) with its bags and quantity. Tick "Only Items With Stock
            Held" to list just those items. "Value ₹" still counts the whole
            quantity, held or not. On an earlier day these columns do not show,
            because what is held changes from hour to hour. Print, PDF and
            Excel carry "Held" and "Free" too.
          </li>
          <li>
            Click ▸ at the left of an item, or its "Quantity", to see its lines
            per batch and bin under it; ▾ closes them. ⇊ "Expand All" at the
            top right of the page opens every item at once, and ⇈
            "Collapse All" folds them all. The warehouse shows the branch's
            name as typed on the branch, and a bin shows its own name alone,
            without its rack. This is how bins read everywhere in MyERP, on
            screens and prints.
          </li>
          <li>
            Type in the "Search" box above any heading to keep only the items
            that match. A search in the "Batch", "Warehouse" or "Bin" box keeps the
            items that have a matching line, opens them on those lines only and
            totals just those lines. Searches in several columns all have to
            match.
          </li>
          <li>
            "Total" adds up the items shown, so a search gives its own total.
            The quantity total shows when they are all in one unit.
          </li>
          <li>
            Click an "Item No" to open that item's own page in the Items master,
            and a "Batch" to open its Batch Trace. Click an item's "Value ₹" to
            open its "Stock Ledger" for all batches and bins up to the "As On"
            day. On a batch line, and on the line of an item in one batch and
            bin, the "Quantity" and "Value ₹" open the Stock Ledger already set
            to that batch, warehouse and bin. All open in the same tab; "Close"
            or Back returns to the Stock Summary as you left it. Ctrl+click
            opens a new tab.
          </li>
          <li>
            "Actions ▾" offers each of print, PDF and Excel twice. "Print All",
            "Download PDF All" and "Export All" take every item on the day.
            "Print Filtered", "Download PDF Filtered" and "Export Filtered" take
            only the items your column searches show, with their total, and name
            the searches under the title; they are greyed out until something is
            typed in a search box. The grey figure at the right of each says how
            many items it holds.
          </li>
          <li>
            "Actions ▾" › "Choose Columns…" picks which columns show and in
            what order, as on every list: untick "Item Group", "Brand", "Rate ₹"
            or any other you do not need, and drag the rest into your own order.
            "Item No" and "Item Name" always show. Your choice is kept under your
            own sign-in. The search boxes, the "Total" line, Print, PDF and
            Excel all follow the columns you chose. "Held" and "Free" are offered
            only when "As On" is today.
          </li>
          <li>
            Print and PDF follow "Expand All" and "Collapse All". After
            "Collapse All", each item prints on one
            line. After "Expand All", each item's line prints in
            bold on a light green band, its "Item Group" and "Brand" under its
            name, and its batch and bin lines under it. The Excel file then
            keeps every column: each item's line is bold, and its batch lines
            under it repeat the item's number, name, group and brand, so
            Excel's own sort and filter work on any line. The batch lines are
            grouped under their item, so Excel's "1" and "2" buttons at the top
            left show items only or every batch.
          </li>
          <li>
            "Schedule Email…" mails the report as the tick is set when you
            save the schedule: one line per item, or with batches and bins.
          </li>
          <li>
            The value is what the goods were received at: the order rate before
            GST plus any charge ticked to be added to stock cost. A supplier's
            bill at another rate changes it from the bill's date.
          </li>
          <li>
            Opened from the Items screen, the list shows that one item opened
            down to its batches and bins; "Show all items" brings back the
            rest.
          </li>
        </ul>
        <h3>Stock Ledger</h3>
        <ul>
          <li>
            Pick the "Item", and the "From" and "To" dates (From starts at 1
            April of the year). "Warehouse", "Batch" and "Bin" narrow it to one
            place or one batch.
          </li>
          <li>
            The first line is the "Opening" balance on the From date. Each line
            after it is one entry: its date, its number (click it to open the
            entry), the batch and bin, the quantity "In" or "Out", and the
            "Balance" and "Value ₹" after it. The last line is the "Closing"
            balance.
          </li>
          <li>
            A cancelled entry shows twice: once as made and once, greyed and
            marked "(cancelled)", taking it back out. A supplier's bill at a
            different rate shows as a "(rate change)" line that changes only the
            value.
          </li>
          <li>
            Tick "Show Held Stock" to see, under "Closing", the stock kept aside
            today under "Held Today": one line for each pick list or
            manufacturing order still holding the item, with its sales order and
            customer, batch, bin and bags, and the quantity held in "Out". "Open"
            means the pick list is made but the goods are not picked yet;
            "Picked" means the goods are picked and wait for the delivery note.
            The last line, "Free to Use", is Closing less everything held. It
            follows the "Warehouse", "Batch" and "Bin" choices, and shows only
            when "To" is today. Held stock is still in the balance and value
            until it is delivered or issued.
          </li>
          <li>
            "Actions ▾" › "Choose Columns…" picks which columns show and in
            what order: untick "Batch", "Bin", "Value ₹" or any other you do not
            need, and drag the rest into your own order. "Date" and "Entry"
            always show. The Opening, Closing and "Held Today" lines and "Print"
            and "Download PDF" follow your columns. Your choice is kept under
            your own sign-in.
          </li>
        </ul>
        <h3>Stock Ageing</h3>
        <ul>
          <li>
            Shows how old the stock is on the "As On" day, valued at what it
            cost (FIFO), so slow and old stock can be cleared first. "Store",
            "Item Group" (with its sub-groups) and "Brand" narrow it.
          </li>
          <li>
            Age counts from the day the stock first came in: a batch from its
            first Goods Receipt, Production Entry or Opening Stock. Moving it
            to another store with a Stock Transfer keeps that day. Stock with no
            batch is taken as the newest of what came in, because the oldest
            goes out first. A customer's own goods are left out.
          </li>
          <li>
            The four figures at the top: "FIFO Stock Value ₹" (the same total
            as Stock Summary on that day), "Value Older Than 180 Days ₹",
            "Weighted Average Age" (each line's age weighted by its value) and
            "Slow Moving Items": items with stock older than "Slow Moving
            After" (90 days to start) and nothing gone out of the store(s)
            shown in those days.
          </li>
          <li>
            "Value by Age" shows the stock in five age groups: 0–30, 31–60,
            61–90, 91–180 and 180+ days (red). "By Store" splits each store the
            same way, with its average age and the part older than 180 days.
            Click a bar, a store's name or one of its figures to list just that
            stock under "Oldest Stock"; "Show All" brings back the rest.
          </li>
          <li>
            "Oldest Stock" lists each item, batch and store, oldest first: the
            day it came in, its age, quantity, value, "Last Stock Out" (the
            last sale, issue to production or transfer out of the item), "Best
            Before" and a "Status": "Past Best Before", "Best Before Soon"
            (within 60 days), "No Stock Out" or "Slow Moving". The "Status"
            picker shows one kind only. Click the item to open it, the batch
            to trace it, and the value to open its Stock Ledger.
          </li>
          <li>
            "Actions ▾" prints or downloads both tables as a PDF, or exports
            them to Excel.
          </li>
        </ul>
        <h3>Batch Cost</h3>
        <ul>
          <li>
            Shows what each batch cost, item by item, and how that cost was
            built up. Pick "Received From" and "To": each batch received in
            those dates shows under its item. "Show" can also be "Batches in
            stock on To date", for every batch still in stock that day however
            long ago it came. "Store", "Item Group" and "Brand" narrow it, and
            "Cost Not Final Only" keeps the batches whose cost can still change.
          </li>
          <li>
            The report shows one line per item, with nothing wrapped: a long
            item or supplier name ends in "…" and shows in full when you point
            at it. The item line gives the average for the period: "Purchase
            Rate ₹" and "Cost / Unit ₹", each weighted by the quantity received,
            with the cheapest and dearest batch on a small line under the cost
            when they differ (left out when every batch cost the same), "Over" (how much the
            cost is above the purchase rate), "Qty Received" and "Value ₹". With
            "Batches in stock on To date" these become "Qty Left" and "Value
            Left ₹".
          </li>
          <li>
            "Batch" shows the item's batch when it has only one, or how many it
            has ("3 batches"). Click ▸ beside the item to see its batches, one
            line each, or ⇊ "Expand All" at the top right of the page to
            open every item (⇈ "Collapse All" folds them again). Type in the
            search box above "Item" to find items by code or name, and above
            "Batch" to find batches by number: the items open to show only the
            matching batches.
          </li>
          <li>
            Click ▸ beside a batch (or beside an item with one batch) to see
            where its cost came from: the "Store", the "Receipt" (click it to
            open the goods receipt), the supplier in full and, for an import,
            the "Foreign Rate". Under them each cost step shows with the entry
            that made it: the goods on the receipt (an import's in rupees at
            the receipt's exchange rate; opening stock at its own rate), charges
            on the receipt, the supplier's bill difference, debit notes and
            customs duty from the Bill of Entry (BCD, SWS and other duty; IGST
            is input credit, so it is not cost). Then what was used and what is
            left. Click the batch number for its Batch Trace.
          </li>
          <li>
            "Cost" says "Final", "Bill Pending" (the receipt is not fully billed
            yet) or "Duty Pending" (an import with no Bill of Entry yet); an
            item with several batches says how many are still pending ("2
            Pending").
          </li>
          <li>
            "Choose Columns…" in "Actions" adds "Store", "Charges ₹", "Duty ₹",
            "Bill Diff &amp; Notes ₹" (what the supplier's bill changed against
            the receipt, less debit notes), "Qty Left" or "Value Left ₹".
          </li>
          <li>
            A bill, debit note or bill of entry that comes after part of the
            batch was used still counts whole in the batch's cost; the share for
            the goods already used went to the ledgers that booked their use in
            the books, and the cost steps say how much. The box "Where the Extra
            Cost Came From" adds this up for every step, and "Watch" lists
            batches still waiting for a bill or duty, items dearer than in the
            same length of time before, items whose batches cost 3% or more
            apart, and cost that came late.
          </li>
          <li>
            Items that are not batch-tracked are not in this report; the Stock
            Summary shows their value. "Actions ▾" has "Print", "Download PDF",
            "Export to Excel" and "Choose Columns…".
          </li>
        </ul>
        <h3>Item Setup Check</h3>
        <ul>
          <li>
            Lists the items whose setup is not complete, so that planning, draft
            orders, posting or GST cannot run on their own, for the company
            picked at the top right. Each item shows a mark for every thing
            missing: red when the automatic step stops or skips the item, amber
            when it still runs but has to guess (an "Expected Delivery" on the
            order date, a rate of 0).
          </li>
          <li>
            "Items" is "In Use (stock, or entries in last 12 months)" at first:
            items with stock in the company, or a stock entry, purchase order or
            sales order in it in the last 12 months. Pick "All Active Items" to
            check the whole list. "Branch" checks Stock Planning at one branch
            only; "Check", "Item Group" and "Main Fulfilment" narrow the list.
            The boxes above the list count the items with a mark in each area
            ("Planning", "Manufacturing", "Customer Goods", "Ledgers", "GST");
            click one to show that area only, and click it again for all.
          </li>
          <li>
            The checks: "No Main Fulfilment" and "No Stock Planning" (items that
            keep stock; charges such as freight are left out), "No Transfer From
            Branch", "No Preferred Supplier", "Supplier Has No Ledger Here", "No
            Lead Time" and "No Buying Rate" (no supplier price or buying price
            list rate valid today) for purchased items, "No Default BOM" and "No
            Best Before" (batch items) for manufactured ones, "No Customer" and
            "Twin Not Customer Provided" (Bill and Hold) for customer goods, the
            item group's "Stock Ledger", "COGS/Expense Ledger" and "Sales
            Ledger" for this company, "No GST Rate" and "No Delivery HSN" (job
            work). The box "What Is Checked" under the list says, for each,
            which items it looks at and what stops without it.
          </li>
          <li>
            Click a mark, or "Fix ›" for the first one, to open where it is set:
            the item at its section ("Stock Planning", "Purchase", "GST" and so
            on), the item's main group at its "Accounts" box for a ledger, the
            supplier's ledger in this company (or "Add ledger" with the supplier
            already picked) for a supplier ledger, or a new BOM for the item.
            "Close" comes back to this list. Click the item code to open the
            item.
          </li>
          <li>
            An Owner can use "Mark Not Needed…" on an item to tick the marks it
            never needs in this company (for example an item bought only on
            demand, never planned), with a reason. Those marks are hidden until
            "Show Marked Not Needed" is ticked, and then show grey with "(not
            needed)".
          </li>
          <li>
            "Actions ▾" has "Choose Columns…", "Print", "Download PDF", "Export
            to Excel" (every item, not just the page shown) and "Schedule
            Email…", to have the list mailed on a schedule.
          </li>
        </ul>
        <Note>
          To check a goods receipt: the Stock Summary should show the accepted
          quantity of each item in the bins it was put away in, and the Stock
          Ledger of the item should list the receipt's number with the same
          quantities.
        </Note>
      </>
    ),
  },
  {
    id: "purchase-reports",
    title: "Purchase reports",
    summary:
      "Purchase orders that still have goods to come, every order line with what was ordered, received, billed and is still to come, the Purchase Register of every bill with its GST and TDS, the Reverse Charge Register with its GSTR-3B figures, the GSTR-2B Reconciliation of our bills against what the suppliers filed, the TDS Register of TDS to deposit and file, the Lower TDS Certificates with what each has used and has left, the Item-wise Purchase Analysis of what was bought and at what rates, the Supplier-wise Purchase Summary of what was bought from each supplier, the Rate Variance of bill rates against the agreed order rates and what is still to recover, the Purchase Price History of every rate paid for an item or item group over time, the Order, Receipt and Bill Match of each goods receipt line against its order and bills, Supplier Performance with a score for each supplier, Supplier Complaints Analysis of the complaints raised by supplier, type, item or month, Purchase Returns and Debit Notes with the GST and TDS taken back and what is still to debit, Goods Due and Reorder with the goods still to come, whether stock lasts until they arrive and what to order now, Payment Due and Cash Outflow with what must be paid to suppliers and the government week by week against the cash and bank balance, the Purchase MIS with purchases, suppliers, items, GST input and payables on one page, Accounts Payable: what is owed to each supplier, bill by bill, aged, and Expenses Against Bills: the freight and other expense bills tracked against each purchase or sales bill.",
    body: (
      <>
        <p>
          Click "Reports" in the top menu, point at "Purchase", then at a group:
          "Orders and Receipts" (Pending Purchase Orders, Procurement Tracker,
          Goods Due and Reorder, Order, Receipt and Bill Match), "Registers"
          (Purchase Register, Purchase Returns and Debit Notes, Expenses Against
          Bills), "Item-wise" (Item-wise Purchase Analysis, Purchase Price
          History, Rate Variance), "Supplier-wise" (Supplier-wise Purchase
          Summary, Supplier Performance, Supplier Complaints), "Payables"
          (Accounts Payable, Payment Due and Cash Outflow), "GST and TDS"
          (GSTR-2B Reconciliation, Reverse Charge Register, TDS Register, Lower
          TDS Certificates) and "MIS" (Purchase MIS). These reports show the
          company picked at the top right. Anyone whose role may see purchase
          entries can open them. Each one has the "Actions ▾" button with
          "Choose Columns…", "Print", "Download PDF" and "Export to Excel".
          Print, PDF and Excel take every row that matches, not only the page on
          screen.
        </p>
        <h3>Pending Purchase Orders</h3>
        <ul>
          <li>
            One line for each submitted order that still has goods to come. A
            line of the order is pending while less than its quantity has been
            received and nobody has used "Close Line" on it. Drafts, cancelled
            orders and orders received in full are left out.
          </li>
          <li>
            In the "Show" box, "PO Date From" and "To" choose the orders by
            their date (from 1 April of this year to today when you start),
            "Branch" keeps one branch, and "Late Deliveries Only" keeps only the
            orders whose "Expected Delivery" date has passed.
          </li>
          <li>
            The columns are "PO No", "PO Date", "Supplier", "Expected Delivery",
            "Days Late" (days since the expected date, in red), "Purchaser",
            "Branch", "Lines Pending", "Order Value ₹" and "Pending Value ₹"
            (both before GST; the pending value is the quantity still to come at
            the order rate) and "Status" ("Ordered" or "Part received").
          </li>
          <li>
            The list shows 25 orders a page. Type in the "Search" box above a
            heading to find orders (a date as 27-11-2026, or part of it), and
            click a heading to sort by it; click again to sort the other way.
            The "Total" line at the bottom adds up every page.
          </li>
          <li>Click a PO number to open the order.</li>
        </ul>
        <h3>Procurement Tracker</h3>
        <ul>
          <li>
            One line for each line of a submitted order: what was ordered, what
            has come in, what has been billed and what is still to come.
          </li>
          <li>
            In the "Show" box, "PO Date From", "To" and "Branch" work as above.
            "Lines" picks "Pending only" (lines with goods still to come; where
            you start), "Received" (lines received in full, or closed with
            "Close Line") or "All".
          </li>
          <li>
            The columns are "Supplier", "PO No", "PO Date", "Expected Delivery"
            (in red when it has passed and goods are still to come), "Item
            Code", "Item Name", "Unit", "Qty Ordered", "Qty Received" (accepted
            on submitted goods receipts), "Balance", "GRN No" (the latest goods
            receipt against the line), "Qty Billed" (on purchase invoices) and
            "Status" ("Pending", "Part received", "Received" or "Closed").
          </li>
          <li>
            "Choose Columns…" in "Actions ▾" can add "Rate ₹", "Pending Value ₹"
            (the balance at the order rate, before GST), "Purchaser", "Branch"
            and "Closed Reason", and hide or move the others.
          </li>
          <li>
            25 lines a page, a "Search" box above each heading, and a click on a
            heading sorts by it. Click a PO or GRN number to open it.
          </li>
        </ul>
        <h3>Expenses Against Bills</h3>
        <ul>
          <li>
            The freight, loading, clearing and other expense bills tracked
            against a purchase or sales bill (the "Expense Against" box on a
            Purchase Invoice without goods receipt), one line per purchase or
            sales bill, with "Bill Value ₹" before GST, the number of "Expense
            Bills", "Expenses ₹", "% of Bill" and, for purchases, "Value With
            Expenses ₹" as a guide to the landed cost. The books and stock
            values stay as posted. It is also under Reports › Sales › Registers.
          </li>
          <li>
            Click the arrow at the left of a line to see its expense bills under
            it, each with its supplier, where it was booked and the amount put
            against this bill. Click a number to open the bill.
          </li>
          <li>
            In the "Show" box, "Bill Date From" and "To" choose the purchase or
            sales bills by their own date (this month when you start), "Bills"
            keeps purchase or sales bills only, "Expense Ledger" counts only the
            expense bills booked to that ledger, and "Search" finds a bill
            number or party. "Show Expense Bills Not Linked to Any Bill" adds a
            line, at the end, for the expense bills of the period that are not
            put against any bill yet, so they can be tagged. Drafts and
            cancelled bills are left out. The totals and the boxes at the top
            cover every page; Print, PDF and Excel list every bill with its
            expense bills.
          </li>
        </ul>
        <h3>Purchase Register</h3>
        <ul>
          <li>
            Every submitted purchase bill in the period, one line each, with its
            GST and TDS: bills against goods receipts, bills without goods
            receipt (expense bills) and supplementary bills. Drafts and
            cancelled bills are left out. Use it to check the books against
            GSTR-2B and to file GSTR-3B.
          </li>
          <li>
            In the "Show" box, "Posting Date From" and "To" choose the bills by
            their posting date (this month when you start), "Branch" keeps one
            branch and "Bill Type" keeps "Against GRN", "Service Invoice",
            "Without GRN (goods not in stock)" or "Supplementary" bills. A bill
            entered without a goods receipt shows as "Service Invoice" when
            every line on it is a service (an item of type Service, or a ledger
            line with a SAC code starting 99); a bill for goods not kept in
            stock, or for goods and services together, shows as "Without GRN".
          </li>
          <li>
            "Include Debit Notes" (ticked when you start) adds the submitted
            debit notes, in red, with every amount minus, so the totals are the
            net purchases for the period. A debit note goes with the type of the
            bill it is against. Its "Bill No" is the supplier's note number, or
            "Against" and the bill's number.
          </li>
          <li>
            "One Line per GST Rate" splits a bill that carries more than one GST
            rate (say goods at 5% and freight at 18%) into one line per rate,
            and adds a "GST %" column. The bill's round off and TDS stay on its
            first line, so the totals do not change.
          </li>
          <li>
            The boxes above the list add up every page: "Bills", "Taxable Value
            ₹", "CGST + SGST ₹", "IGST ₹", "Bill Total ₹" (with the GST under
            it) and "TDS Deducted ₹". The "By GST Rate" box under the list gives
            the taxable value and GST at each rate.
          </li>
          <li>
            The columns are "Entry No" (click it to open the bill or debit
            note), "Posting Date", "Supplier", "Supplier GSTIN", "Bill No",
            "Bill Date", "Bill Type", "Taxable ₹", "CGST ₹", "SGST ₹", "IGST ₹",
            "Bill Total ₹" and "TDS ₹". "Choose Columns…" can add "Branch",
            "Credit Term", "Due Date" (the first due date of the bill) and
            "Round Off ₹".
          </li>
          <li>
            25 lines a page, a "Search" box above each heading (a date as
            01-11-2026, or part of it) and a click on a heading sorts by it.
          </li>
          <li>
            "Print" and "Download PDF" in "Actions ▾" make the coloured print:
            the company heading, "Shown", "Totals" and "By GST Rate" boxes, then
            every bill with the supplier's GSTIN and the bill date under them,
            the headings on every page and "Page n of m". "Export to Excel"
            gives every line in the columns you chose.
          </li>
          <li>
            "Reverse Charge Only" keeps the reverse charge bills (and leaves out
            debit notes). "Choose Columns…" can add "Reverse Charge", which
            marks those bills "RCM": on them the GST columns are the tax we pay
            ourselves, not tax on the supplier's bill.
          </li>
        </ul>
        <h3>Reverse Charge Register</h3>
        <p>
          Every submitted reverse charge bill (see "Reverse charge" in the
          chapter "Purchase invoices"), with the figures for GSTR-3B. Open it
          from "Reports › Purchase › GST and TDS › Reverse Charge Register".
        </p>
        <ul>
          <li>
            In the "Show" box, "Month" picks one of the last twelve months, or
            set "Posting Date From" and "To" yourself. "Branch" keeps one
            branch. "Show Only" keeps "Unregistered Suppliers", "Services From
            Abroad", "Not in GSTR-2B Yet" or "Input Credit Not Claimable".
          </li>
          <li>
            The columns are "Posting Date", "Entry No · Bill No" (click it to
            open the bill), "Supplier" (with the GSTIN, or "Unregistered" or
            "Abroad"), "Service · GST %", "Taxable ₹", "IGST ₹", "CGST ₹", "SGST
            ₹" (the GST we pay), "Self Invoice" (its number, for unregistered
            and overseas suppliers) and "GSTR-2B": "Matched" when the bill is in
            the uploaded 2B, "Not in 2B yet" for a registered supplier who has
            not filed it, or "Not in 2B (no GSTIN)" for a supplier who never
            files one. A search box above each heading, a click on a heading
            sorts, and the total line is under the list.
          </li>
          <li>
            The "For GSTR-3B" box gives what to enter in the return for every
            bill in the dates and branch, whatever "Show Only" keeps: "3.1(d)"
            the taxable value and the GST to pay in cash, "4A(2)" the input
            credit on services from abroad and "4A(3)" the input credit on the
            other reverse charge bills. Bills whose input credit cannot be
            claimed are left out of 4A.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF" and "Export to Excel":
            every bill in the columns you chose, then the GSTR-3B figures.
          </li>
        </ul>
        <h3>GSTR-2B Reconciliation</h3>
        <ul>
          <li>
            Sets our submitted purchase bills and debit notes against the
            GSTR-2B the suppliers filed, line by line, so you know which input
            credit to claim in GSTR-3B. Each line is accepted, kept pending or
            rejected, as on the GST portal's Invoice Management System, and what
            is not settled comes back the next month.
          </li>
          <li>
            Download the JSON from the GST portal (Returns › GSTR-2B › Download
            JSON), then "Upload GSTR-2B (JSON)…". The month and GSTIN are read
            from the file. Uploading the same month again updates its lines and
            keeps the actions already taken. The line above the button says
            which file is loaded, when the portal made it and who uploaded it.
          </li>
          <li>
            In the "Show" box, "Return Period" is the 2B month, "GSTIN" the
            company's or a branch's GSTIN, "View" shows "Bills" (one line each)
            or "Suppliers" (one line per supplier with what is missing and what
            differs), and "Match" keeps one kind of line. "Include Earlier
            Months Not Yet Settled" (ticked when you start) also shows the bills
            and 2B lines of earlier months still open; they show in yellow with
            their month under the match, such as "Sep 2026 bill".
          </li>
          <li>
            A bill is matched on the supplier's GSTIN and the bill number;
            capitals, spaces, "/" and "-" and leading zeros are ignored. The
            "Match" column says "Matched" (taxable value and GST agree within ₹1
            and the date is the same), "Amount Differs", "Date Differs",
            "Probable Match" (same supplier, date and amounts, number written
            differently), "ITC Not Available" (the 2B says so), "Not in 2B" (the
            supplier has not filed it; your credit is at risk) or "Not in Books"
            (no bill entered for it). A debit note is matched against the
            supplier's credit note in 2B, with minus amounts.
          </li>
          <li>
            A line the supplier marked reverse charge in 2B shows "Reverse
            charge" under its match. When our bill and the 2B line disagree
            about it, the line says "Reverse charge differs" and which side says
            yes: check with the supplier, or switch the bill.
          </li>
          <li>
            Exact matches are accepted on upload ("Auto, on upload"). For the
            rest, use the buttons on the line, or tick several lines and use
            "Accept Ticked…", "Keep Ticked Pending…" or "Reject Ticked…".
            "Accept" asks for the "ITC to Claim" (the supplier's value in 2B,
            ours, or a part typed in, never more than the supplier's) and the
            month to "Claim In". "Keep Pending" and "Reject" ask for a reason;
            every action can carry a "Note". "Undo" takes an action back. On a
            "Probable Match", "Match" links the two and "Not the Same" keeps
            them apart. A bill that is not in 2B cannot be accepted; keep it
            pending until the supplier files it.
          </li>
          <li>
            The boxes at the top: "Accepted", "To Settle", "Kept Pending", "ITC
            at Risk ₹" (GST on bills not in 2B or with ITC not available),
            "Rejected" and "ITC to Claim in 3B ₹" (what was accepted for this
            month, including bills of earlier months). The tabs "To Settle",
            "Kept Pending", "Accepted", "Rejected" and "All" show those lines.
          </li>
          <li>
            "Actions ▾" holds "Print Not Settled" (the lines not yet accepted or
            rejected, to follow up), "Print All", "Download PDF", "Export to
            Excel", "Excel for GST Portal (IMS Actions)" (one line per 2B
            document with your action, to enter on the portal) and "Choose
            Columns…". Uploading the file and the actions need a role that may
            submit purchase entries; others can look and print.
          </li>
        </ul>
        <h3>TDS Register</h3>
        <p>
          The TDS deducted on purchase bills, the TDS a debit note takes back,
          and the TDS added or reversed by TDS Adjustments, with what has to be
          deposited and when. It is the list to pay TDS from each month and to
          prepare the quarterly TDS return (Form 140, earlier 26Q).
        </p>
        <ul>
          <li>
            Each line is one section on one entry. "Credit Date" is the bill's
            posting date. "Section" shows the Income-tax Act 2025 number with
            the old one under it. Debit notes show in red as minus. Click an
            entry number to open the bill, debit note or TDS Adjustment.
          </li>
          <li>
            Pick a "Quarter" to fill "Credit Date From" and "To", or type the
            dates. "Section" and "Branch" narrow the lines. "Show Only" picks
            "Not Yet Deposited", "Overdue", "No PAN" or "Higher or Lower Rate".
            Tick "Include Bills Below Limit (No TDS)" to see bills of a TDS
            section where nothing was deducted because the year was still below
            the limit.
          </li>
          <li>
            "View" shows "Entries", or one line per section ("Sections"), or per
            supplier and section ("Deductees").
          </li>
          <li>
            "Reason (Form 140)" is the code the return asks for when TDS is not
            at the usual rate: "C" for the higher rate when the supplier has no
            PAN, "Y" for no TDS below the limit, "T" for no TDS on a
            transporter's freight after its declaration, and "A" with the
            certificate's number for a lower or nil rate under a supplier's
            certificate (see "Lower TDS Certificates" in the chapter "Purchase
            invoices"). A bill line split by a certificate gives two lines, one
            for each rate.
          </li>
          <li>
            "Deposit" shows when each line must be paid: by the 7th of the next
            month, and by 30 April for March. Past that date it reads "Past due"
            with the interest of 1.5% a month or part of one, for information.
            Challans are not entered in MyERP yet, so a line reads "Deposited"
            only once its quarter is marked "Return Filed" in TDS Check.
          </li>
          <li>
            The boxes at the top: "TDS Deducted ₹", "Amount Credited ₹",
            "Deductees" (with how many have no PAN), "To Deposit by …", "Overdue
            ₹" with the interest, and when the quarter's Form 140 is due. Under
            the table, "By Section" and "Deposit Due" (month by month, section
            by section, as each section is paid on its own challan).
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel", "Excel
            for Form 140 (26Q) Deductee Details" (one row per deduction in the
            return's order, challan columns blank, to hand to the return
            software or the CA), "Suppliers Without PAN…" (switches to those
            suppliers, to ask them for their PAN) and "Choose Columns…".
          </li>
        </ul>
        <h3>Lower TDS Certificates</h3>
        <ul>
          <li>
            "Reports" › "Purchase" › "Lower TDS Certificates" lists this
            company's lower or nil TDS certificates, entered on the suppliers'
            ledgers: "Supplier", "PAN", "Certificate No.", "Section", "Rate %",
            "Valid From", "Valid To" (with "ends in n days" when 15 days or
            fewer are left), "Limit ₹", "Used ₹", "Left ₹", "Bills" and
            "Status", with totals. "Certificates" picks "Current" (valid now or
            later), "Used Up", "Expired" or "All"; "Search" finds a supplier,
            PAN, number or section. "Actions ▾" holds "Print", "Download PDF"
            and "Export to Excel".
          </li>
          <li>
            The bell tells the company's purchasers and Owners once when less
            than 10% of a certificate's limit is left, and once 15 days before
            it ends while some of its limit is left, so the supplier can be
            asked for a new certificate.
          </li>
        </ul>
        <h3>Item-wise Purchase Analysis</h3>
        <p>
          What was bought in a period, item by item: how much, at what rates,
          for what value, and how that compares with an earlier period. It reads
          submitted bills, less debit notes.
        </p>
        <ul>
          <li>
            Pick "Posting Date From" and "To". "Compare With" sets the earlier
            period: "Previous period" (the same number of days just before),
            "Same period last year" or "No comparison". "Group By" gives one
            line per "Item", "Item Group", "Brand" or "HSN". "Item Group",
            "Brand", "Supplier" and "Branch" narrow the bills; an item group
            takes in the groups under it.
          </li>
          <li>
            "Less Debit Notes (Returns)" takes goods sent back off the quantity
            and value, and a debit note for a rate charged higher off the value
            only. Supplementary bills (rate revisions) add to the value, not the
            quantity. Tick "Include Items Not Kept in Stock (bills without GRN)"
            to add the items on bills made without a goods receipt.
          </li>
          <li>
            Each line shows "Bills", "Suppliers", "Net Qty" (with what was
            returned under it), "Avg Rate ₹" (value divided by quantity, with
            the lowest and highest bill rate under it), "Last Rate ₹" with its
            date, "Value ₹" before GST and its "Share" of the total. With a
            comparison, "Earlier Avg Rate ₹" shows the rate in the earlier
            period with its change (red when up, green when down), and "Qty vs
            Earlier" the change in quantity, or "new". Quantity is in the unit
            on the bill, so an item billed in two units gives two lines; a group
            line whose items use different units shows "mixed" and no quantity.
          </li>
          <li>
            Click ▸ at the start of a line to see its bills, supplementary bills
            and debit notes under it; click an entry number to open it, or the
            item code to open the item.
          </li>
          <li>
            The boxes at the top: "Items Bought" (with how many are new),
            "Purchase Value ₹ (before GST)", "Compared With …", "Rates Up",
            "Rates Down" and the share of the "Top 3 Lines". Under the table,
            "By Item Group" and "Watch": rates that moved more than 5% from the
            earlier period or differ more than 5% between bills, and how many
            items came from a single supplier.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
          <li>
            "Compare With" "Last 2 years" to "Last 5 years" shows one column per
            year instead, each the same dates (1 Apr to 7 Dec this year against
            1 Apr to 7 Dec of each year before). "Year Columns Show" picks
            "Value", "Quantity" or "Avg Rate" for those columns. "A Year" is the
            growth a year since the line's first year in the columns, and
            "Share" is this year's. Click ▸ to see the line's quantity, average
            rate, value, bills and suppliers, and main supplier for every year,
            in rows under the same year columns. Click a year's heading to sort
            by it. The boxes at the top show this year with a small bar per
            year: "Items Bought", "Purchase Value ₹", "Avg Rate, Same Items"
            (the rate change a year of the items bought in every year), "New
            Items" and the "Top 10 Lines". Under the table, "By Item Group" by
            year and "Watch": rates rising while quantity falls, quantities
            falling, big new items and items no longer bought. Print, PDF and
            Excel follow the year columns.
          </li>
        </ul>
        <h3>Supplier-wise Purchase Summary</h3>
        <p>
          What was bought from each supplier in a period, with the GST, the
          returns, the TDS and what each supplier is still owed, set against an
          earlier period.
        </p>
        <ul>
          <li>
            Pick "Posting Date From" and "To" and "Compare With" ("Previous
            period", "Same period last year" or "No comparison"). "Item Group",
            "State" and "Branch" narrow the bills. "Less Debit Notes (Returns)"
            takes debit notes off; "Include Bills Without GRN (services,
            expenses)" adds bills made without a goods receipt. "Same PAN as One
            Supplier" joins supplier ledgers whose parties share a PAN into one
            line.
          </li>
          <li>
            Each line shows "Bills", "Items", "Taxable ₹", "GST ₹", "Debit Notes
            ₹", "Net Purchases ₹" (before GST, after debit notes), its "Share",
            "Earlier ₹" with the change or "new", "TDS ₹", "Still Owed ₹" (the
            supplier's unpaid bills today, from Accounts Payable, with the
            overdue part) and the "Last Bill" date. With an "Item Group" picked,
            the figures come from that group's bill lines and TDS is not shown.
          </li>
          <li>
            Click ▸ at the start of a line to see the items bought from that
            supplier, with links to its "Ledger Statement", "Accounts Payable"
            and "Purchase Register". Click the supplier's name to open its
            Ledger Statement for the dates.
          </li>
          <li>
            The boxes at the top: "Suppliers" (new and unregistered), "Net
            Purchases ₹", "Compared With …", "Top 5 Suppliers", "GST on Bills ₹"
            and "Still Owed ₹" with the overdue part. Under the table, "By
            State" (own state with CGST and SGST, or other states with IGST) and
            "Watch": a supplier over 30% of the value, bills past their due
            date, suppliers without a GSTIN, and suppliers bought from earlier
            but not in these dates.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
          <li>
            "Compare With" "Last 2 years" to "Last 5 years" shows one column per
            year of net purchases, each the same dates, for every supplier
            billed in any of those years (one that stopped shows a blank this
            year). "With Us Since" is the year of the supplier's first bill in
            our books. Click ▸ to see the supplier's bills, items, GST, debit
            notes, Supplier Performance score and main item for every year, in
            rows under the same year columns. The boxes at the top: "Suppliers
            Billed", "Net Purchases ₹", "New This Year", "Stopped" and "Top 5
            Suppliers". Under the table, "By State" by year and "Watch":
            suppliers growing fast, the biggest supplier's share rising,
            suppliers falling and suppliers that stopped. Print, PDF and Excel
            follow the year columns.
          </li>
        </ul>
        <h3>Rate Variance</h3>
        <p>
          Each billed line's rate set against the rate agreed on its purchase
          order, what the difference cost, and how much of it rate debit notes
          have taken back. Bills without a goods receipt have no order rate and
          are left out.
        </p>
        <ul>
          <li>
            Pick "Posting Date From" and "To". "Compare Bill Rate With" is the
            "Order Rate (agreed)" or the "Last Rate Paid" (the item's previous
            bill in the same unit). "Show Only" picks "All differences", "Billed
            above", "Billed below" or "Still to recover". "Ignore Differences
            Under %" hides small differences (0 shows every line). "Group By"
            gives one line per "Bill Line", "Item", "Supplier" or "Purchaser".
            "Item Group", "Purchaser", "Branch" and "Locked Prices Only" narrow
            the lines.
          </li>
          <li>
            Each line shows the "Bill Date", the "Purchase Invoice" with the
            supplier's bill number, the "Supplier · Purchaser", the "Item", the
            "Order · Price" with where its rate came from ("Locked" for the
            supplier's own price or a price list, "Typed" otherwise), the "Qty",
            the "Order Rate ₹", the "Bill Rate ₹", the "Variance ₹ · %" (red
            costs more, green cost less), the "Debit Note" that took some back,
            and the "Still to Recover ₹".
          </li>
          <li>
            "Still to Recover" is the part above the order rate that no rate
            debit note ("Rate charged higher") covers yet. Its "Make Debit Note"
            button starts one for that bill, or reads "Open Saved Draft" when
            one is already saved.
          </li>
          <li>
            Click ▸ at the start of a line to see its rate trail: the order, the
            goods receipt, the bill, any debit notes and supplementary bills,
            and the last 3 rates paid for the item.
          </li>
          <li>
            The boxes at the top: "Bill Lines Checked", "Billed Above Agreed ₹",
            "Recovered by Debit Notes ₹", "Still to Recover ₹", "Billed Below
            Agreed ₹" and "Typed Rates". Under the table, "By Supplier" and
            "Watch": lines above a locked price with no debit note, suppliers
            above their agreed rate on 3 or more bills, orders whose rate was
            typed, and items billed above the last rate paid.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
        </ul>
        <h3>Purchase Price History</h3>
        <p>
          Every rate paid for one item, or for all the items of an item group
          together, over time, supplier by supplier, against the agreed price.
        </p>
        <ul>
          <li>
            Pick "Show For": "Item" (then pick the "Item", typing to search the
            items bought) or "Item Group" (the group and its sub-groups). Then
            "Posting Date From" and "To", the "Supplier", "Rate Shown" ("Bill
            Rate", or "Landed Rate" with the freight and other charges put to
            stock cost on the goods receipt), "Chart By" ("Month", "Week" or
            "Quarter") and "Show the Agreed Price Line".
          </li>
          <li>
            Rates are in rupees per the item's main unit, before GST, after rate
            debit notes and supplementary bills. For an item group they are
            averages by quantity across its items; items bought in a different
            unit from the rest are listed but left out of the group figures.
          </li>
          <li>
            The boxes at the top: "Last Rate Paid", "Average Rate (by qty)",
            "Lowest", "Highest", "Change in the Dates" and "Agreed Price Today"
            from the buying price lists and suppliers' own prices.
          </li>
          <li>
            The chart has one line per supplier and a dashed line for the agreed
            rate on the purchase orders. "By Supplier" gives each supplier's
            bills, quantity, average and last rate. For one item, "Agreed Price
            Changes" lists when its price list or a supplier's own price
            changed; for a group, "By Item" lists each item (click one to see
            its own history).
          </li>
          <li>
            "Every Purchase" lists each bill line with its order and where the
            rate came from, the "Order Rate ₹", the "Bill Rate ₹" (marked when
            above the order), the "Landed Rate ₹", the change "vs Previous" bill
            and the "Batch".
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
        </ul>
        <h3>Order, Receipt and Bill Match</h3>
        <p>
          The 3-way match: every goods receipt line checked against its purchase
          order line and the bills for it, for quantity, rate and GST rate, and
          what is still to be billed or recovered.
        </p>
        <ul>
          <li>
            Pick the "GRN Date From" and "To", "Show Only" ("Not matched", "All
            lines", "Not billed or part billed", "Billed more than kept", "Rate
            differs", "GST % differs" or "Received more than ordered"), the
            "Supplier", the "Branch", "Ignore Rate Differences Under %" and
            "Group By" ("Receipt Line", "Goods Receipt", "Purchase Order" or
            "Supplier").
          </li>
          <li>
            Each line shows the "Ordered" qty, the "Accepted" qty (received less
            rejected, with what was returned under it), the "Billed" qty with
            the bills, the "Qty Gap", the "Order Rate ₹" with the bill rate
            under it and the "Value Gap ₹" before GST. Red means billed for more
            than was kept or above the order rate; amber means still to be
            billed.
          </li>
          <li>
            "Match" says "Matched", or what differs: "Not Billed" (with the days
            since the goods came), "Part Billed", "Billed … More" (goods sent
            back that the bill still charges, with no debit note), "Rate
            Higher", "Rate Lower", "GST % differs" or "Received … More Than
            Ordered". Debit notes and supplementary bills count. "Make Bill"
            opens a Purchase Invoice for the receipt and "Make Debit Note" a
            debit note on the bill; both say "Open Saved Draft" when one is
            already saved.
          </li>
          <li>
            Click ▸ on a line to see its trail: the order, the receipt, any
            returns, every bill and debit note, and the gap.
          </li>
          <li>
            The boxes at the top give the lines checked and matched, "Received,
            Not Billed ₹", "Billed More Than Kept ₹", "Billed Above Order Rate
            ₹" and the GST and over-ordered counts. Under the list, "By Supplier
            (with a gap)" and "Watch" (bills for goods sent back, receipts with
            no bill for 30 days or more, GST rate differences and receipts above
            the order).
          </li>
          <li>
            Bills without a goods receipt are expense bills and are left out.
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
        </ul>
        <h3>Supplier Performance</h3>
        <p>
          How each supplier did on delivery, quality, price and paperwork for
          the orders placed in the dates picked, with a score out of 100 against
          an earlier period.
        </p>
        <ul>
          <li>
            Pick the "Order Date From" and "To", "Compare With" ("Previous
            period", "Same dates last year" or "No comparison"), the "Supplier",
            "Item Group", "Branch", "Late After (Days)" (days of grace after the
            expected delivery date) and "At Least (Orders)".
          </li>
          <li>
            Each supplier shows "On Time" (order lines received in full by the
            expected date, with the average days late under it), "Qty Filled",
            "Lead Time" (order to first receipt), "Rejected", "Returned",
            "Complaints" (the supplier complaints raised in the dates, with
            their value as a share of the supplier's bills before GST; a
            complaint closed as "Explanation Accepted" does not count, one
            "Rejected by Supplier" still does), "Quality" (out of 100, with what
            it was before complaints in brackets; can be added with "Choose
            Columns…"), "Billed Above Order ₹" (the rate difference not yet
            recovered by a debit note), "Bills Matched" (as in Order, Receipt
            and Bill Match) and "In GSTR-2B" (its bills found in an uploaded
            GSTR-2B).
          </li>
          <li>
            "Score" is out of 100: On Time 35, Quality 25, Qty Filled 15, Price
            15 and Paperwork 10, as the "How the Score Is Made" box explains.
            Quality is 100 less 10 for each 1% of qty rejected or returned, and
            less 10 more for each 1% of the supplier's billed value under
            complaint. 85 and over is grade A, 70 and over B, below that C. The
            change against the earlier period is shown under it.
          </li>
          <li>
            Click ▸ on a supplier to see its late or short deliveries, what was
            rejected, damaged cartons, rates above the order and bills not in
            GSTR-2B. "Watch" names suppliers whose score fell 5 or more, with
            rejections or returns above 3%, or late on a third of their orders.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Choose Columns…".
          </li>
        </ul>
        <h3>Supplier Complaints Analysis</h3>
        <p>
          The complaints sent to suppliers in the dates picked (Entry › Purchase
          › Supplier Complaints; drafts are left out), to see which suppliers,
          problems and items keep coming back and whether things get better.
        </p>
        <ul>
          <li>
            Pick "From", "To", "Show By" ("Supplier", "Complaint Type", "Item",
            "Item Group" or "Month"), a "Complaint Type" and a "Supplier".
            Complaint types are put together ignoring capitals and extra spaces.
          </li>
          <li>
            The boxes at the top give the "Complaints" (and their share of the
            bills of the period), how many are still "Open" (and past their
            reply date), the "Value Affected" before GST, what was "Recovered"
            and the "Avg Days to Settle" of resolved or closed ones.
          </li>
          <li>
            Each line shows "Complaints", the "Main Type" (or "Main Supplier" by
            complaint type), "Open", "Value Affected ₹", "Recovered ₹", "Avg
            Days to Settle" and "Last Complaint". By supplier and by month it
            also shows the "Bills" of the period and complaints as "% of Bills".
            By item and item group a complaint counts once for each of its
            items, with the value of those lines.
          </li>
          <li>
            Click a count (or the "Complaints" box) to open those complaints in
            the Supplier Complaints list; "Show All" there brings back the whole
            list.
          </li>
          <li>
            "Actions ▾" holds "Print", "Download PDF", "Export to Excel" and
            "Schedule Email…" to have it mailed on a schedule.
          </li>
        </ul>
        <h3>Purchase Returns and Debit Notes</h3>
        <p>
          Every debit note to suppliers with the GST and TDS it takes back, and
          every purchase return with what is still to be debited, in the dates
          picked.
        </p>
        <ul>
          <li>
            Pick "Date From" and "To", the "Supplier" and the "Branch". On the
            "Debit Notes" tab, "Kind" keeps "Goods returned", "Rate charged
            higher" or "Charges claimed back", "Group By" shows one line per
            "Note", "Supplier", "Reason" or "Month", and "Show Cancelled" adds
            cancelled notes (marked, and left out of the totals).
          </li>
          <li>
            "Debit Notes" shows the note with the supplier's credit note number
            under it (in red when none is typed yet), the supplier and GSTIN,
            the bill it is against and its purchase return, the kind and
            reasons, "Taxable ₹", "GST ₹" (the input credit reversed), "Total
            ₹", "TDS Back ₹" (the TDS taken back from the bill) and "GSTR-2B":
            "In 2B" when the supplier's credit note is in an uploaded GSTR-2B,
            "Amount differs" when its taxable value is more than ₹1 apart, and
            "Not in 2B yet". Click ▸ to see a note's items and charges.
          </li>
          <li>
            "Purchase Returns" shows each submitted return with its transporter,
            LR and e-way bill, the goods receipt and items, the reason, qty and
            value, the debit notes that settle it and "Still to Debit ₹". A
            return with something still to debit has "Make Debit Note" ("Open
            Saved Draft" when a draft exists).
          </li>
          <li>
            Under the table, "By Kind and Reason" and "By Supplier" total the
            notes, and "Watch" names returns not yet debited, credit notes whose
            amount differs in GSTR-2B, and notes with no supplier credit note
            number. "Actions ▾" holds "Print", "Download PDF", "Export to Excel"
            and "Choose Columns…" for the tab on screen.
          </li>
        </ul>
        <h3>Goods Due and Reorder</h3>
        <p>
          For one branch: the goods still to come on purchase orders, by
          expected date, whether the stock lasts until they arrive, and what to
          order now.
        </p>
        <ul>
          <li>
            Pick "As On" (today when you start), the "Branch", "Supplier", "Item
            Group" and "Daily Use From Last" (30, 60, 90 or 180 days). On the
            "Goods Due" tab, "Show Only" keeps "Overdue only", "Stock runs out
            first" or "Overdue and this week".
          </li>
          <li>
            "Goods Due" lists every submitted order line with goods still to
            come (closed lines are left out) under "Overdue", "This week", "Next
            week" and "Later". Each line shows "Still to Come", "Value ₹", "In
            Stock" and "Stock Lasts": the stock less what is reserved, divided
            by the average daily use (goods sold, used, issued to production or
            sent to other branches; goods sent back to suppliers do not count).
          </li>
          <li>
            "Status" is "On track", "Late", or "Runs out first" (in red) when
            the stock runs out before the expected date, or a late order's stock
            lasts less than a week. Under it is the last reminder sent. A late
            line has "Email Supplier", which opens the order's pending-supply
            reminder. Click ▸ to see the order, its receipts, reminders and the
            stock.
          </li>
          <li>
            "Reorder" lists the items set to "Purchase" in the item's Stock
            Planning for the branch that are short even after everything due (as
            on Stock Check), and those whose "Order By" date (the day the stock
            runs out less the item's lead time) falls within 14 days. It shows
            the suggested qty, the preferred supplier and rate, and "Open Saved
            Draft" when a draft order for the item exists. Tick lines ("Tick All
            Short" ticks the short ones) and click "Make Draft Orders" to make
            one draft purchase order per supplier; check and submit each one.
          </li>
          <li>
            Under the table, "Due by Week ₹" shows the value due week by week,
            "By Supplier" the lines due, late lines and each supplier's on-time
            share over the last 90 days, and "Watch" items that run out first,
            late orders with no reminder, suppliers often late, and items with
            no preferred supplier. "Actions ▾" holds "Print", "Download PDF",
            "Export to Excel" and "Choose Columns…" for the tab on screen.
          </li>
        </ul>
        <h3>Payment Due and Cash Outflow</h3>
        <p>
          What the company must pay suppliers and the government, week by week,
          and how long the cash and bank balance lasts.
        </p>
        <ul>
          <li>
            Pick "From" (today when you start), "Weeks Ahead" (4, 8, 13 or 26),
            the "Branch", "Supplier Group" and "Supplier", and tick the kinds to
            count: "Bills", "Received, Not Billed", "On Order" and "TDS".
          </li>
          <li>
            "Bills" are submitted purchase bills and bills from the old books,
            still owed after TDS, debit notes and payments, due on the dates of
            the bill's credit term (the same figures as Accounts Payable).
            "Received, not billed" is goods received with no bill yet, valued at
            the order rate with GST and due by the order's credit term counted
            from the receipt. "On order" is goods still to come, due by the
            order's credit term: an advance from the order date, the rest from
            the expected delivery date. These two are estimates (order charges
            such as freight are not counted, nor orders in a foreign currency).
            "TDS" is TDS deducted and not yet deposited, due by the 7th of the
            next month (30 April for March).
          </li>
          <li>
            Advances already paid come off. An advance against a purchase
            order comes off that order: first goods received but not billed,
            then what is still to come (its advance part first). A plain "On
            Account" advance comes off the supplier's bills, then receipts,
            then orders. The line says "less advance" with the payment number
            and amount, and a line the advance covers in full is left out.
          </li>
          <li>
            An MSME supplier (one with an "MSME / Udyam registration" in its
            documents) must be paid within 45 days of the goods, so its dates
            never fall later than that; "MSME Past 45 Days" shows its bills
            already past it, whose expense is not allowed in income tax until
            paid.
          </li>
          <li>
            The boxes at the top show "Overdue", "Due This Week", "Next 30 Days"
            and "Next … Weeks" (both with what is overdue), "MSME Past 45 Days"
            and "Cash and Bank": the balance of the cash and bank ledgers on the
            From date and the week it is used up (money coming in is not
            counted). "Outflow by Week" shows each week's payments by kind, with
            the running total Σ under each bar in red once it passes the cash
            and bank.
          </li>
          <li>
            The "Payments" tab lists every payment under "Overdue", "This week",
            "Next week" and the weeks after, with its kind, who to pay, the
            bill, receipt or order it is for, and "How the Date Is Worked Out".
            Bills and TDS past their date are overdue; an estimate whose date
            has passed falls in the first week. Tick bills (or "Tick All
            Overdue") to see what they come to; "Make Payment" makes one draft
            payment per supplier for the ticked bills (see "Payments to
            suppliers").
          </li>
          <li>
            The "By Supplier" tab shows each supplier (and TDS) against the
            weeks; click a supplier to see its lines. Under the table, "By
            Kind", "Biggest Payees, Next 30 Days" and "Watch" (MSME bills past
            45 days, cash running short, advances due, goods not billed for
            long, TDS to deposit). "Actions ▾" holds "Print", "Download PDF",
            "Export to Excel" and "Choose Columns…" for the tab on screen.
          </li>
        </ul>
        <h3>Purchase MIS</h3>
        <p>
          Reports › Purchase › MIS › "Purchase MIS" shows the whole of buying on
          one page, for a period, against the same days last year.
        </p>
        <ul>
          <li>
            "Show": pick a "Period" ("This Financial Year", "This Quarter",
            "This Month", "Last Month", "Last Financial Year") or type "From"
            and "To" ("Custom"). "Compare With" is "Same period last year", "The
            period before" (the same number of days just before), "Last 2 years"
            to "Last 5 years" (see below) or "Nothing". "Branch" shows one
            branch. Tick "All Group Companies" to add up every company of the
            group that you may see.
          </li>
          <li>
            Six figures at the top: "Net Purchases" (submitted bills less debit
            notes, before GST, with the change against the comparison), "Bills"
            with the suppliers and items, "GST Input" with how much of it
            GSTR-2B shows (a month's GSTR-2B counts once it is out on the 14th
            of the next month; before that its GST is "awaited"), "Payables"
            with what is overdue and what is owed to MSME suppliers past 45
            days, "Open Orders" with the late ones, and "Billed Above Order
            Rate" with what is still to recover by debit note.
          </li>
          <li>
            The boxes: "Purchases by Month" (a line, the comparison dotted), "By
            Item Group" (a ring), "Top 10 Suppliers" and "Top 10 Items" (bars
            with their share), "Payables by Age" (days past due on the To date),
            "GST Input by Month" (in GSTR-2B, not in it, not out yet), "Supplier
            Scores" (grades A, B, C from Supplier Performance for the last 90
            days), "Watch" (MSME bills past 45 days, rates up, bills missing
            from GSTR-2B, late orders, grade C suppliers, goods not billed for
            over 15 days, money to recover) and "Month by Month". Each box's
            link at its top right, and each Watch line's link, opens the report
            behind it.
          </li>
          <li>
            "Actions ▾" holds "Print" and "Download PDF" (the figures, the month
            table, the top suppliers and items and the Watch list on a landscape
            page) and "Export to Excel" (each box on its own sheet).
          </li>
          <li>
            "Compare With" "Last 2 years" to "Last 5 years" puts the same days
            of each earlier financial year side by side (1 Apr to 7 Dec this
            year against 1 Apr to 7 Dec of each year before). The six figures
            show this year with a small bar per year and the "growth a year"
            from the first year with bills. The boxes: "Purchases by Month" (one
            line per year, this year green), "Year by Year" (bars and a table
            with growth and debit notes), "Top Suppliers by Year" and "Month by
            Month" (a column per year and the change on last year). Years before
            the books start stay blank. Payables, open orders and supplier
            grades are as on today, so they show only in the normal view. Print,
            PDF and Excel follow the years view.
          </li>
        </ul>
        <h3>Accounts Payable</h3>
        <ul>
          <li>
            What the company owes its suppliers on a day, bill by bill. A bill
            is a submitted purchase invoice (also a supplementary bill or a bill
            without goods receipt) or a supplier's bill brought from the old
            books on the ledger's opening balance. What is still owed on it is
            the bill amount less the TDS deducted, less debit notes against it,
            less payments. Payments will count once the Payment entry is built;
            until then the "Paid" column stays empty.
          </li>
          <li>
            In the "Show" box: "As On" is the day the report is for (today when
            you start; entries dated later are left out). "View" picks
            "Suppliers" (one line per supplier) or "Bills" (every open bill).
            "Age By" picks "Due Date" (days past the due date, where you start)
            or "Bill Date" (days since the bill). "Group" keeps the suppliers
            whose ledger sits in one account group, say "Sundry Creditors - Tea"
            or "Sundry Creditors - Packing Material"; a group takes in every
            group under it, and "Sundry Creditors" (where you start) shows them
            all. The totals and the prints follow it, and the print heading
            names the group. "Branch" keeps the bills of one branch (bills from
            the old books have no branch, so they show only with "All
            branches"), "Purchaser" the suppliers of one purchaser, and "Overdue
            Only" only bills past their due date.
          </li>
          <li>
            Due dates come from the bill's credit term, counted from the bill
            date. A term in parts (say half in 30 days, half in 60) ages each
            part on its own. A debit note or TDS Adjustment comes off the latest
            due date first.
          </li>
          <li>
            "Suppliers" view: "Supplier", "Code", "Credit Term", "Bills", the
            ageing columns "Not Due ₹", "1-30 ₹", "31-60 ₹", "61-90 ₹" and "Over
            90 ₹" (days past the due date; 61 days and more in red), "Total Due
            ₹" and "Oldest Overdue". Aged by bill date, the columns are "0-30",
            "31-60", "61-90", "91-180" and "Over 180". "Purchaser" can be added
            with "Choose Columns…".
          </li>
          <li>
            Click a supplier to see its ageing at the right with its overdue
            bills. There, "Show Bills" opens the Bills view for that supplier
            alone ("Show All Suppliers" goes back to all), "Open Ledger
            Statement" opens its ledger, "Print Outstanding Statement" prints
            the supplier's open bills to send to them, and "Email Outstanding
            Statement" mails that print to the supplier's contacts from the
            company's mailbox (contacts marked "Accounting" are offered first).
          </li>
          <li>
            "Bills" view: the bills grouped under each supplier, with the
            supplier's totals on its heading line. The columns are "Bill No"
            (the supplier's number; click it to open the purchase invoice), "Our
            Entry", "Bill Date", "Due Date", "Bill Amount ₹", "TDS ₹", "Debit
            Notes ₹", "Paid ₹", "Balance ₹", "Days Overdue" and "Age". The small
            grey line under an amount says what made it: the TDS section and
            rate (and any TDS Adjustment), the debit note numbers, the payment
            numbers.
          </li>
          <li>
            Tick the box at the left of a bill to add it to the green line above
            the list, which counts the bills ticked and what they come to ("To
            Pay"). Ticks stay as you move between pages; "Clear Ticks" removes
            them. "Make Payment" there makes one draft payment per supplier for
            the ticked bills (see "Payments to suppliers"). A bill already in a
            draft payment says "in draft payment" under "Paid ₹".
          </li>
          <li>
            Both views show 25 lines a page, with a "Search" box above each
            heading and a click on a heading to sort. "Actions ▾" holds "Choose
            Columns…", "Print", "Download PDF" and "Export to Excel" (every
            line, not only the page), and two prints for management: "Summary
            with Ageing" (the ageing boxes and one line per supplier) and
            "Summary with Bills" (the same, then each supplier's open bills).
          </li>
          <li>
            The supplier's "Outstanding Bills" print shows the company heading,
            the supplier's address, GSTIN, PAN and code, a summary, "In Plain
            Words" (what we owe them), the open bills with their TDS, debit
            notes and payments, the ageing boxes, and "Please Confirm" asking
            them to confirm the balance within 15 days, beside the signature.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "sales-reports",
    title: "Sales reports",
    summary:
      "Pending Sales Orders: every order line still to send and what is next for it. Pending Despatch: pick lists picked but not yet sent. Sales Order Tracker: every order line from order to bill, with its stage and next step. Order, Delivery and Bill Match: each delivery note line against its order and invoice, with any gap. Salesman-wise Sales and Commission: each salesman's sales, target and commission. Payment Due and Cash Inflow: the money customers should pay, week by week. E-invoice and E-way Bill Status: each invoice's IRN and e-way bill, and what needs action. Sales Register: every submitted invoice with its GST and e-invoice. Sales Returns and Credit Notes: every credit note, why it was given, the GST taken back and the goods that came back. GSTR-1 Return: a GSTIN's month in the portal's tables, checked, as a JSON file to upload. Customer-wise Sales Summary: what each customer bought, net of credit notes, with what they still owe and a grade. Customers Gone Quiet: customers who have not ordered for much longer than they usually do. Sales MIS: the period on one page for the owner. Gross Margin: sales less the batch cost of the goods sent, by item, invoice or customer (Owner and Accounts). Sales Price History: every rate an item was sold at, customer by customer, against the price list. Rate Variance: sales below the price list or party price and rate credit notes, with what they gave away. Accounts Receivable: what each customer owes, invoice by invoice, aged, with the customer's credit limit.",
    body: (
      <>
        <p>
          Click "Reports" in the top menu and point at "Sales". The sales
          reports sit in groups, each opening its own list to the right:
          "Orders and Despatch" (Pending Sales Orders, Pending Despatch, Sales Order Tracker, Order, Delivery and Bill Match),
          "Registers" (Sales Register, Sales Returns and Credit Notes), "Item-wise" (Item-wise Sales Analysis, Gross Margin, Sales Price History, Rate Variance), "Customer-wise" (Customer-wise Sales Summary, Customers Gone Quiet), "Salesman-wise" (Salesman-wise Sales and Commission),
          "Receivables" (Accounts Receivable, Payment Due and Cash Inflow), "GST and E-invoice" (GSTR-1 Return, E-invoice and E-way Bill Status, TDS Deducted by Customers) and "MIS" (Sales MIS).
          A report shown greyed with "(coming next)" is not built yet. For
          example, Reports › Sales › Orders and Despatch › "Pending Sales
          Orders". These reports show the company picked at the top right.
          Anyone whose role may see sales entries can open them. Each one has the "Actions ▾" button with
          "Choose Columns…", "Print", "Download PDF" and "Export to Excel".
          Print, PDF and Excel take every row that matches, not only the page on
          screen.
        </p>
        <h3>Pending Sales Orders</h3>
        <ul>
          <li>
            One row for each line of a submitted order that still has goods to
            send: "SO No" (with "Part delivered" when some of the order has
            gone), "Customer", "Item Code", "Item", "Branch", "Delivery By",
            "Days Late", "Ordered", "Delivered", "Pending" and "Pending Value
            ₹" (the quantity still to send at the order rate, before GST).
            Lines closed with "Close Line" are left out.
          </li>
          <li>
            "State" says what is next: "Waiting for Stock" (the line is on no
            pick list), "To Pick" (on an open pick list) or "Picked" (picked and
            ready for its delivery note). The pick list number opens the list;
            the order number opens the order.
          </li>
          <li>
            Under "Show" choose a "Branch" or a "State", or tick "Late Only"
            or "Part Delivered Only". The boxes at the top count the "Orders",
            the "Pending Value", the "Late" orders, the orders "Waiting for
            Stock" and the "Part Delivered" orders, over every page.
          </li>
          <li>
            The Sales Orders list also has a "Pending" column (lines still to
            send and their value) and a "Pending to send" view.
          </li>
        </ul>
        <h3>Pending Despatch</h3>
        <ul>
          <li>
            One row for each pick list that has been picked (its "Submit")
            whose goods have not yet gone out on a submitted delivery note,
            oldest picked first: "Pick List", "Order · Customer" (with the item,
            or how many items), "Branch", "Picked On", "Waiting" (days since it
            was picked), "Delivery By" (with how late), "Bags", "Qty" (when the
            list holds one item), "Value ₹" (the picked quantity at the order
            rate, before GST) and "Delivery Note" ("Draft" when one is saved,
            else "None yet").
          </li>
          <li>
            The button at the end of a row is "Make Delivery Note", or "Open
            Saved Draft" when a draft delivery note is already saved for that
            pick list. Stores staff whose role may see stock can open this
            report too.
          </li>
          <li>
            Under "Show" choose a "Branch" or tick "Late Only". The boxes at the
            top count the pick lists "Pending Despatch" (and their customers),
            the "Value Waiting", the "Late" ones and the "Draft Notes", over
            every page. "Actions ▾" also has "Schedule Email…", for example to
            mail it to the despatch team every morning.
          </li>
          <li>
            The "Pending Despatch" lines on the Warehouse, Sales and Owner home
            pages open this report.
          </li>
        </ul>
        <h3>Sales Order Tracker</h3>
        <ul>
          <li>
            Reports › Sales › Orders and Despatch › "Sales Order Tracker" shows
            every line of the submitted sales orders dated in the period ("Order
            Date From" and "To", from 1 April by default), from order to bill:
            "Order · Date", "Customer", "Item", "Ordered", "Picked",
            "Delivered", "Billed", "Pending", "Delivery By" (with how many days
            late), "Stage" and "Next".
          </li>
          <li>
            "Picked" is what has been delivered plus what waits on a picked pick
            list; "Billed" is the quantity on submitted sales invoices. "Stage"
            is "Waiting for stock" (on no pick list), "To pick", "Picked", "Part
            delivered", "Delivered, not billed", "Billed" or "Closed" (Close
            Line). "Next" says what to do, with a link: the pick list to pick or
            to make a delivery note from, the delivery note to invoice, or for a
            line waiting for stock the manufacturing order or purchase order made
            for it.
          </li>
          <li>
            Under "Show", "Lines" is "Pending only" (still to deliver, or
            delivered but not invoiced), "Billed" or "All"; pick a "Customer",
            "Salesman", "Branch" or "Stage", or tick "Late Only". The boxes at
            the top ("Order Lines", "Pending Lines", "Late", "Waiting for
            Stock", "Delivered, Not Billed", "Fully Billed") and "By Stage"
            cover the dates and choices whatever "Lines" says. "Watch" names the
            late lines, delivery notes over 2 days old not yet invoiced, and what
            the lines waiting for stock wait on.
          </li>
          <li>
            Click ▸ on a line to see its pick lists, delivery notes and invoices
            as rows under it, each quantity under "Picked", "Delivered" or
            "Billed". "Choose Columns" adds "Rate ₹", "Value ₹", "Pending Value
            ₹", "Pick List", "DN No", "Invoice No", "Salesman" and "Branch".
          </li>
        </ul>
        <h3>Order, Delivery and Bill Match</h3>
        <ul>
          <li>
            Reports › Sales › Orders and Despatch › "Order, Delivery and Bill
            Match" puts each line of the submitted delivery notes dated in the
            period ("DN Date From" and "To") against its order and its invoice:
            "Delivery Note · Date", "Customer", "Item", "Ordered", "Delivered",
            "Billed", "Gap" (sent less billed), "Gap Value ₹" (at the note's
            rate), "Match" and "Action". Bill and Hold and Goods Stay in Place
            notes are included.
          </li>
          <li>
            "Match" is "Not billed", "Billed less", "Billed more", "Rate
            differs" (an invoice rate other than the order's), "Short sent" (the
            note sent less than was picked, with its "Why Not Sent") or
            "Matched". "Action" is "Make Invoice" for a line not billed, or
            "Open Saved Draft" when a draft invoice is already saved, and "Open
            Invoice" where the invoice differs.
          </li>
          <li>
            Under "Show" pick "Gaps only" (the default) or "All lines", a
            "Match", a "Customer" or a "Branch". The boxes at the top ("DN
            Lines", "Matched", "Not Billed", "Billed Less", "Rate Differs",
            "Short Sent"), "By Customer" and "Watch" (notes over 7 days not
            billed, rates that differ, invoices billed less) cover every line in
            the dates.
          </li>
          <li>
            Click ▸ on a line to see its order, pick list, delivery note and
            invoices as rows under it, each quantity under "Ordered",
            "Delivered" or "Billed" and each rate under "Item". "Choose Columns"
            adds "Sales Order" and "Invoice No".
          </li>
        </ul>
        <h3>Salesman-wise Sales and Commission</h3>
        <ul>
          <li>
            Reports › Sales › Salesman-wise › "Salesman-wise Sales and
            Commission" shows each salesman's sales for the period: "Customers",
            "Invoices", "Sales ₹", "Credit Notes ₹", "Net Sales ₹", "Target ₹",
            "Achieved", "Collected ₹", "Commission %" and "Commission ₹". Sales
            from orders with no salesman show on a "No salesman" line.
          </li>
          <li>
            The salesman of an invoice is the one on its sales order; a credit
            note goes to its invoice's salesman. "Commission %" and the monthly
            "Target ₹" come from Masters › People, "Commission and Target". Each
            invoice uses the rate in force on its date (a * after the rate means
            it changed in the period); the target adds each month's target, part
            months by their days.
          </li>
          <li>
            "Commission On" is "Net Sales" (sales less credit notes, before GST)
            or "Collected". "Collected ₹" is what receipts dated in the period
            settled on the salesman's invoices: the money received, the TDS the
            customer deducted and earlier advances set against them (receipts
            on opening bills go to the customer's salesman). Commission on
            collected is on the part before GST, at the rate in force on the
            invoice's date. Pick a "Salesman" (or
            "No salesman") or a "Branch", or tick "Show Last Year" for a "Last
            Year ₹" column of the same dates a year back.
          </li>
          <li>
            The boxes at the top give "Net Sales ₹", "vs Target", "Collected ₹",
            "Commission ₹", the "Top" salesman and the sales with "No Salesman".
            "Net Sales by Month" draws the five biggest salesmen; "Watch" names
            salesmen below target, with credit notes over 5% of their sales, sales
            with no salesman, salesmen with sales but no commission set, and
            "Uncollected": salesmen whose invoices are over 30 days past due.
            Click ▸ on a salesman to see their customers as rows under the same
            headings. The report posts nothing.
          </li>
        </ul>
        <h3>Payment Due and Cash Inflow</h3>
        <ul>
          <li>
            Reports › Sales › Receivables › "Payment Due and Cash Inflow" shows
            the money customers should pay, week by week from "As On" for the
            "Weeks" picked (4, 8, 13 or 26): one row per customer with
            "Overdue ₹", the next six weeks one by one, "Rest ₹" for later weeks,
            the total for the weeks and "Pays In (avg)": how many days the
            customer really took over the last 12 months, from the invoice date
            to each receipt that settled it, weighted by the amount, with its
            credit days under it (red when 15 days or more beyond them).
          </li>
          <li>
            It adds three kinds ("By Kind"): "Invoices due" (what is still owed on
            invoices and opening bills, on their due dates, as in Accounts
            Receivable), "Delivered, not billed" (delivery notes not yet
            invoiced, at the order rate with GST, due the credit days after the
            note) and "Orders to bill" (what is still to send on open orders, due
            the credit days after "Delivery By"; untick "Include Open Orders" to
            leave them out). An estimate whose date has passed falls in the first
            week.
          </li>
          <li>
            Advances already received come off. An advance against a sales
            order comes off that order: first its goods delivered but not
            billed, then what is still to send. A plain "On Account" advance
            comes off the customer's invoices due, then deliveries, then
            orders. The line says "less advance" with the receipt number and
            amount, and a line the advance covers in full is left out.
          </li>
          <li>
            The boxes at the top give "Overdue ₹", "Due This Week ₹", "Next 4
            Weeks ₹" and the total. "With Payables" sets it against Payment Due
            and Cash Outflow for the same weeks (for people who may see
            Purchase). Receipts (with the customer's TDS) are taken off as on
            Accounts Receivable. "Avg Days to Pay" is the same days as "Pays
            In" over all customers, beside the average credit terms. "Money
            Coming In by Week" draws each kind, each week named by its first
            day (point at it for the whole week); "Watch" names money over 90 days
            overdue, customers over their credit limit, "Slow payer" customers
            and the biggest week.
          </li>
          <li>
            Pick a "Customer", "Salesman" (the customer's salesman) or "Branch".
            Click ▸ on a customer to see their invoices, delivery notes and
            orders as rows under it, each amount under its week.
          </li>
        </ul>
        <h3>Sales MIS</h3>
        <ul>
          <li>
            Reports › Sales › MIS › "Sales MIS" puts the period on one page:
            "Net Sales ₹" (invoices less credit notes, before GST, against the
            comparison), "Gross Margin" (only for people who may see the Gross
            Margin report), "Orders Booked ₹", "Receivables ₹" (with how many
            days of sales they are and the overdue part), "Returns" (credit
            notes as a share of sales) and "Customers Buying" (with the new
            ones).
          </li>
          <li>
            "Period" picks this financial year, quarter or month, last month or
            last financial year, or type "From" and "To". "Compare With" sets
            the second line on "Net Sales by Month" and the "Last Year" column:
            the same days last year, the period just before, or nothing; "Last
            2 years" to "Last 5 years" shows the same days of each earlier year
            side by side (net sales, credit notes, output GST, invoices,
            customers, items sold, average invoice, month by month and the top
            customers by year). Pick a
            "Branch", or tick "All Group Companies" to add up every company you
            may see.
          </li>
          <li>
            The boxes: "Net Sales by Month", "By Item Group", "Top 10
            Customers", "Receivables Age", "Salesmen" (net sales and how much
            of the target), "GST and E-invoice" (output GST, the latest month
            marked filed in GSTR-1, credit notes GST back, IRN missing),
            "Watch" (margin down, customers gone quiet, late orders, more than
            90 days overdue, IRN missing, sales down) and "Month by Month".
            Each box's link opens its report. "Actions ▾" holds "Print",
            "Download PDF" and "Export to Excel".
          </li>
        </ul>
        <h3>Customers Gone Quiet</h3>
        <ul>
          <li>
            Reports › Sales › Customer-wise › "Customers Gone Quiet" lists the
            customers who have not ordered for much longer than they usually
            do: "Customer", "Salesman", "Last Order", "Days Since", "Usual Gap
            (Days)", "Overdue By", "Last 12 Months ₹" and "Used to Buy" (their
            two biggest items).
          </li>
          <li>
            "Usual Gap" is the middle (median) number of days between the
            customer's orders in the 12 months up to "As On"; a customer needs
            at least 3 orders there. "Quiet When" says how far past it counts as
            quiet ("1.5× usual gap", "2× usual gap", "3× usual gap"), and
            "Overdue By" is "Days Since" divided by the usual gap. "Last 12
            Months ₹" is what was invoiced less credit notes; customers below
            "Min Yearly Sales ₹" are left out (₹50,000 to start with; type 0 for
            all).
          </li>
          <li>
            "Salesman" is the salesman on the customer's ledger, else the one on
            their latest order; "Customer Group" is the group the customer's
            ledger sits in. "Share With …" shares the customer with that
            salesman, who gets a bell notice and sees the customer on their home
            page. "Gone Quiet by Salesman" counts each salesman's quiet
            customers; "Also" names customers "Slowing" (the last 3 months 40%
            or more below the same months last year), a "Lost item" (an item
            bought in 3 or more months but not in the last 90 days) and "New"
            customers (first order this quarter). "Schedule Email…" mails it,
            for example weekly to each salesman.
          </li>
        </ul>
        <h3>TDS Deducted by Customers</h3>
        <ul>
          <li>
            Reports › Sales › GST and E-invoice › "TDS Deducted by Customers"
            lists, for the "Quarter" picked, the TDS customers held back on our
            receipts ("TDS Deducted" on the Receipt): "Customer · TAN",
            "Invoice", "Invoice ₹", "Receipt", "Section", "TDS in Receipt ₹",
            "26AS ₹", "26AS" and "Form 16A". It is for the Accounts role and the Owner.
          </li>
          <li>
            "Upload Form 26AS text file…" takes our Form 26AS for the year from
            TRACES (View Tax Credit (Form 26AS), "View As Text", "Export as
            Text"): the .txt, or its zip when the password is the date of
            incorporation. A new upload for the same year replaces the last.
            Only Part I (TDS other than salary) is read.
          </li>
          <li>
            A customer is found in 26AS by the "TAN" on its ledger (beside
            "PAN"). If a customer has no TAN and the 26AS deductor's name is
            the customer's name, the upload fills the TAN in and says so.
          </li>
          <li>
            Each receipt line is paired with one 26AS line of the customer:
            "In 26AS ✓" (same amount within ₹1), "In 26AS, other section"
            (same amount, another section), "Amount differs" (another amount in
            the same quarter) or "Not in 26AS" (ask the customer to file or
            correct its TDS return). A 26AS line with no receipt shows as "Not
            in our books": record the TDS on the customer's receipt. "No TAN"
            means the customer needs its TAN first.
          </li>
          <li>
            The boxes at the top: "TDS Deducted ₹", "In 26AS ₹", "Not in 26AS
            ₹" and "Claimable ₹" (paired lines booked F, final, in 26AS: the
            credit our income tax return can take). "By Quarter" shows the
            year's four quarters; "Watch" names TDS not deposited (booked U, P
            or O in 26AS), the biggest amounts not in 26AS, wrong sections,
            customers without a TAN and 26AS lines not in our books. The TDS
            Receivable entry is posted by the Receipt, not by this report.
          </li>
          <li>
            "Form 16A" shows whether the customer gave its TDS certificate for
            the quarter: "16A ✓" with its number, or "Missing". "Received…"
            records the "Certificate No", "TDS on Certificate ₹" and "Received
            On"; after "Save" add the certificate PDF in its "Attachments" box
            ("Remove" takes back one marked by mistake, once its files are
            removed). "Ask for 16A" opens a mail to the customer listing the
            receipts and TDS of the quarter; it goes from the company's mailbox
            when you press "Send" and is noted in the customer's Activity. The
            "Form 16A" box counts certificates received, "By Quarter" shows
            "16A Received" for each quarter, and "Watch" names past quarters
            with certificates missing.
          </li>
        </ul>
        <h3>E-invoice and E-way Bill Status</h3>
        <ul>
          <li>
            Reports › Sales › GST and E-invoice › "E-invoice and E-way Bill
            Status" lists every submitted sales invoice and credit note dated in
            the period with "Type" (B2B, SEZ, Export, B2C, Credit Note), "Value
            ₹", "E-invoice" ("IRN ✓", "No IRN" or "Not needed"), "IRN On", "E-way
            Bill", "Valid Till" and "Action".
          </li>
          <li>
            An e-invoice is needed for registered business customers, SEZs and
            exports. An e-way bill is needed for goods worth more than the limit
            (₹50,000); once made it shows "Part B missing" without a vehicle
            number, "Expiring" within 24 hours of "Valid Till", then "Expired",
            else "Valid". The limits come from dated GST settings kept centrally,
            so a change in the law is a new dated line, not a code change.
          </li>
          <li>
            The tabs "Needs Action" (IRN missing, e-way bill needed, Part B
            missing or expiring), "All Documents" and "Cancelled" show their
            counts. "Document" picks invoices, credit notes or both. The
            "Action" button ("Make e-invoice", "Download JSON", "Add Vehicle",
            "Extend") opens the document, where it is done. "By Status" counts
            each state; "Watch" names late IRNs, e-way bills ending soon and the
            24-hour window to cancel an IRN.
          </li>
        </ul>
        <h3>Sales Register</h3>
        <ul>
          <li>
            Reports › Sales › Registers › "Sales Register" lists every submitted
            sales invoice dated in the period ("Invoice Date From" and "To"):
            "Invoice No", "Invoice Date", "Customer", "Customer GSTIN", "Place
            of Supply", "Invoice Type", "Taxable ₹", "CGST ₹", "SGST ₹", "IGST
            ₹", "Invoice Total ₹" and "E-invoice" (a tick when the invoice has
            its IRN). Drafts and cancelled invoices are left out.
          </li>
          <li>
            "Invoice Type" comes from the customer's GST type, the same split
            GSTR-1 uses: "B2B" (registered), "SEZ", "B2C" (unregistered or
            consumer) or "Export" (overseas). Pick one in "Invoice Type" to see
            only those. "Branch" is the branch the invoice is billed from;
            "Salesman" is the salesman on the invoice's sales orders.
          </li>
          <li>
            With "Include Credit Notes" ticked, submitted credit notes show in
            red as minus amounts, so the totals are the net sales for the
            period. "One Line per GST Rate" splits an invoice with two rates
            into one line per rate; the totals stay the same.
          </li>
          <li>
            The boxes at the top give the count, taxable value, GST and total,
            and "E-invoice Missing": B2B and SEZ invoices that have no IRN yet.
            Under the list, "By GST Rate" and "By Invoice Type" total every
            page. "Choose Columns…" in "Actions ▾" adds "Against Invoice" (for
            a credit note), "Bill From", "Salesman", "E-way Bill No", "Due
            Date" and "Round Off ₹". "Print" and "Download PDF" give the
            coloured register; "Schedule Email…" mails it on a schedule.
          </li>
        </ul>
        <h3>Sales Returns and Credit Notes</h3>
        <ul>
          <li>
            Reports › Sales › Registers › "Sales Returns and Credit Notes" lists
            every submitted credit note dated in the period ("Date From" and
            "To"), of its three kinds: "Goods come back", "Goods not coming
            back" and "Rate Difference". Each line shows the "Credit Note",
            "Customer · GSTIN", "Against Invoice" (with the invoice date and its
            salesman), "Kind · Reason" (for "Damaged in transit" also the
            invoice's transporter), "Taxable ₹", "GST ₹", "Total ₹", "Goods Back
            at Cost ₹" (the stock value that came back) and "E-invoice" ("IRN
            ✓", "No IRN", or "not needed" for a B2C customer).
          </li>
          <li>
            Pick a "Kind", a "Reason", a "Customer", a "Salesman" or a "Branch"
            to see only those. "Show Cancelled" adds cancelled notes in grey;
            they never count in the totals. Click ▸ to see a note's lines: the
            item, the "Batch", the bin it went "Back Into", the qty, rate,
            taxable value, GST, cost and the bag numbers.
          </li>
          <li>
            The boxes at the top give the count, "Taxable ₹" (returns, not
            back, rate), "GST Taken Back ₹", "Goods Back at Cost ₹", "Returns %
            of Sales" (the credit against the taxable value invoiced in the same
            dates, with the same days last year as "was") and "No IRN"
            (credit notes of registered customers without their e-invoice).
          </li>
          <li>
            "Group By" gives one line per "Customer", "Reason", "Item" (with the
            qty), "Salesman" or "Month" instead of one per note. Under the list:
            "By Kind and Reason", "By Customer" (with the credit as a share of
            that customer's sales in the dates) and "Watch": customers whose
            credits are over 5% of their sales, notes with no IRN, two or more
            "Damaged in transit" notes with the same transporter, and an item
            that came back three times or more. "Print" and "Download PDF" give
            the coloured list; "Schedule Email…" mails it on a schedule.
          </li>
        </ul>
        <h3>GSTR-1 Return</h3>
        <ul>
          <li>
            Reports › Sales › GST and E-invoice › "GSTR-1 Return" gathers one
            GSTIN's sales for one month the way the GST portal asks for them.
            Pick the "Return Period" (month) and the "GSTIN". A company with
            branches in two states files one return for each GSTIN; an invoice
            belongs to the GSTIN of its "Bill From" branch.
          </li>
          <li>
            "Summary by Table" lists each table with its count, taxable value
            and tax: 4A B2B (registered customers), 5 B2CL (unregistered,
            interstate, invoice over ₹1 lakh), 6A Exports, 6B SEZ, 7 B2CS
            (other unregistered sales, summed by state and rate), 8 nil rated,
            9B credit notes (registered and unregistered), 12 the HSN summary in
            its "B2B" and "B2C" tabs, and 13 the documents issued (each number
            series, first and last number, cancelled). Click a table, or a tab
            under "Details", to see its lines; each column has a search box.
          </li>
          <li>
            "Check Before Filing" lists what to put right first: invoices to
            registered customers, SEZ or abroad with no IRN, exports with no
            shipping bill, units with no GST unit (UQC), HSN codes shorter than
            6 digits, and whether the tax here equals the Output IGST, CGST and
            SGST ledgers for the month. "To Fix Before Filing" counts them.
          </li>
          <li>
            "Download GSTR-1 JSON" gives the file to upload on the GST portal
            (Returns › GSTR-1 › Prepare Offline › Upload). Invoices with an IRN
            are already filled on the portal from the e-invoice. "Actions ▾"
            also has "Print", "Download PDF" and "Export to Excel", with the
            summary and every table.
          </li>
          <li>
            After filing on the portal, "Mark as Filed…" keeps the "Filed On"
            date and the ARN, and the screen shows "Filed on …". It does not
            stop entries in that month. People who may submit sales entries can
            mark it, change it or remove it.
          </li>
        </ul>
        <h3>Gross Margin</h3>
        <ul>
          <li>
            Reports › Sales › Item-wise › "Gross Margin" shows what was earned
            on goods sold: "Sales" (value before GST) less "Cost of Goods Sold",
            as "Gross Margin" and "Margin %". The cost is the cost of the very
            batches that went out, carried by each invoice line from its
            delivery note, so the totals match Cost of Goods Sold in the books.
            Only the Owner and people whose role may see the books (Accounts)
            can open it, since it shows costs.
          </li>
          <li>
            Three tabs show the same figures: "By Item" (one line per item,
            with "Last Year %" and "Change" in points), "By Invoice" (one line
            per invoice, credit notes in minus, with a "Note" such as "Line
            below cost") and "By Customer" (one line per customer with the
            salesman and invoice count). Click ▸ on a line to see what is under
            it, each figure under its own column: an item's invoice lines with
            the batch, an invoice's items with the batch, a customer's
            invoices.
          </li>
          <li>
            Filter by "Item Group", "Customer", "Salesman" (the salesman on the
            sales order) and "Branch". With "Include Credit Notes", goods that
            came back take off the sales and their cost; goods not coming back
            and rate differences take off the sales only. Freight and other
            charges billed are left out.
          </li>
          <li>
            The tiles count items and invoices below 10% margin and invoice
            lines sold below cost. "Margin % by Month" draws this year against
            the same months last year, and "Watch" names the weakest items,
            lines sold below cost, customers 5 points or more under the average
            margin and what credit notes took off. "Actions ▾" has "Print",
          </li>
        </ul>
        <h3>Item-wise Sales Analysis</h3>
        <ul>
          <li>
            Reports › Sales › Item-wise › "Item-wise Sales Analysis" gives one
            line per item sold in the dates ("Date From" and "To", by invoice
            date): "Qty Sold (net)", "Avg Rate ₹" (value divided by qty), "Low –
            High ₹", "Last Rate ₹", "Sales Value ₹" (before GST), "Share",
            the change on the earlier period, "Customers" and "Top Customer".
            An item sold in two units gives two lines.
          </li>
          <li>
            "Include Credit Notes" takes goods that came back (or are not coming
            back) off the qty and value, and a rate difference off the value.
            "Compare With" is the same days last year, the period just before,
            or none. "Group By" gives one line per "Item Group", "Brand" or
            "HSN". Pick an "Item Group", "Brand", "Customer", "Salesman" or
            "Branch" to see only those.
          </li>
          <li>
            Click ▸ to see the invoices and credit notes behind a line; each one
            sits under the main headings (qty under "Qty Sold", rate under "Avg
            Rate", value under "Sales Value", customer under "Top Customer").
            Under the list: "By Item Group" and "Watch" (rates down more than 5%,
            items sold more than 60% to one customer, items in stock not sold
            in 90 days, and the fastest growing items). "Actions ▾" has Choose
            Columns, Print, Download PDF, Excel and "Schedule Email…".
          </li>
        </ul>
        <h3>Customer-wise Sales Summary</h3>
        <ul>
          <li>
            Reports › Sales › Customer-wise › "Customer-wise Sales Summary"
            shows one line per customer for the dates picked: "Invoices",
            "Taxable", "GST", "Credit Notes", "Net Sales", "Share" of all sales,
            the change on the earlier period, "Still Owed" (today's open bills,
            with the overdue part under it), "Last Invoice" and a "Grade".
          </li>
          <li>
            "Compare With" picks the same days last year, the period of the
            same length just before, or no comparison; a customer with nothing
            in the earlier dates shows "new". Filter by "Salesman" (the
            customer's own salesman), "State", "Item Group" and "Branch".
            "Include Credit Notes" takes credit notes in the same dates off the
            sales. "Same PAN as One Customer" adds up customers that share a
            PAN (for example branches with their own GSTINs) into one line.
          </li>
          <li>
            "Grade" scores each customer out of 100: paying on time 50 (the
            part of what they owe that is not overdue), returns 30 (full marks
            at 1% of sales or less, none at 5% or more) and growth 20 (full
            marks when sales did not fall). A is 80 or more, B 60 or more,
            else C. Point at the grade to see the marks.
          </li>
          <li>
            Click ▸ on a line to see the items that customer bought, each
            figure under its own column: the item under "Customer", its
            quantity under "Salesman", then invoices, taxable, credit notes,
            net and share. "Collapse All / Expand All" is at the top right of the page.
          </li>
          <li>
            Below the list, "By State" splits net sales by the customer's state
            (your home state marked), and "Watch" lists customers whose sales
            fell by 15% or more, customers with overdue bills, one customer
            above 20% of sales, sales without a GSTIN (B2C) and customers who
            bought in the earlier period but not now. "Actions ▾" has "Print",
            "Download PDF", "Export to Excel", "Choose Columns…" and "Schedule
            Email…".
          </li>
        </ul>
        <h3>Sales Price History</h3>
        <ul>
          <li>
            Reports › Sales › Item-wise › "Sales Price History" shows every
            rate one item was sold at in the dates, per unit before GST in the
            item's main unit, after rate-difference credit notes. "Show For"
            "Item Group" takes all the items of a group and its sub-groups
            together (averages by quantity; items in another unit are listed
            in "By Item" but left out of the figures).
          </li>
          <li>
            The tiles give "Times Sold", the "Average", "Low – High", the
            "Last" rate, the "Change in the Dates" (with the price list's
            change) and "Below List": sales below the list rate. "Rate by
            Month" draws one line per customer and the price list dotted
            ("Chart By" can be week or quarter). "By Customer" gives each
            customer's times, qty, average and last rate, and "Price Changes"
            the item's selling price list lines and party prices by date.
          </li>
          <li>
            "Every Sale" lists each invoice line: "Date", "Invoice",
            "Customer", "Salesman", "Qty", "Sold At", "List Rate", "Rate From"
            ("Party price" or "Price list", both locked on the order, or
            "Typed" when no price was found) and "vs List". For a typed rate,
            "List Rate" is what the customer's price list gave on that day.
            Filter by "Customer" and "Branch"; "Actions ▾" has "Print",
            "Download PDF", "Export to Excel" and "Choose Columns…".
          </li>
        </ul>
        <h3>Rate Variance</h3>
        <ul>
          <li>
            Reports › Sales › Item-wise › "Rate Variance" lists every sale made
            below the list rate, and every rate-difference credit note, with
            "Given Away" = (list rate − rate sold at) × qty. Rates from a party
            price or price list are locked on the order, so a sale goes below
            list only where no price was found and the rate was "Typed", or by
            a "Rate credit note" afterwards.
          </li>
          <li>
            "Compare With" is "Price list on the day" (for a typed rate, what
            the customer's price list gave on the invoice date) or "Last rate
            to this customer" (the customer's previous sale of the item). Filter
            by "Customer", "Salesman", "Item Group" and "Branch";
            "Include Rate Credit Notes" adds the credit notes.
          </li>
          <li>
            The tiles count lines below, what was given away, typed rates, rate
            credit notes, sales above list and the average discount. Click ▸ on
            a line to see its order (and where its rate came from) and the last
            3 rates to this customer, each under its own heading. "By
            Salesman" (with the share of their sales), "By Customer" and
            "Watch" (rate credit notes, items with no price, expired party
            prices) are below. "Actions ▾" has "Print", "Download PDF",
            "Export to Excel" and "Choose Columns…".
          </li>
        </ul>
        <h3>Accounts Receivable</h3>
        <ul>
          <li>
            What customers owe the company on a day, invoice by invoice. An
            invoice is a submitted sales invoice or a customer's bill brought
            from the old books on the ledger's opening balance. What is still
            owed on it is the invoice amount less credit notes against it, less
            receipts (Entry › Accounts › Receipt) with any TDS the customer
            deducted. A receipt's "On Account" advance shows as a minus line.
          </li>
          <li>
            In the "Show" box: "As On" is the day the report is for (today when
            you start). "View" picks "Customers" (one line per customer) or
            "Bills" (every open invoice). "Age By" picks "Due Date" (days past
            the due date, where you start) or "Invoice Date" (days since the
            invoice). "Group" keeps the customers whose ledger sits in one
            account group under "Sundry Debtors" (or a group under that one);
            "Sundry Debtors", where you start, shows them all. "Branch" keeps
            the invoices of one branch (bills from the old books show only with
            "All branches"), "Salesman" the customers of one salesman, "Overdue
            Only" only invoices past their due date, and "Over Credit Limit
            Only" only customers who owe more than their credit limit.
          </li>
          <li>
            Due dates come from the invoice's credit term, counted from the
            invoice date; a term in parts ages each part on its own. A credit
            note comes off the latest due date first.
          </li>
          <li>
            "Customers" view: "Customer", "Code", "Credit Term", "Credit Limit
            ₹" (from the customer's ledger; "No limit" when none is set),
            "Bills", the ageing columns "Not Due ₹", "1-30 ₹", "31-60 ₹", "61-90
            ₹" and "Over 90 ₹" (61 days and more in red), "Total Due ₹" and
            "Oldest Overdue". A red "Over Limit" tag beside Total Due marks a
            customer who owes more than the credit limit. "Salesman" can be
            added with "Choose Columns…".
          </li>
          <li>
            Click a customer to see its ageing at the right, with its credit
            limit, "Over Limit By" when it is over, and its overdue invoices.
            There, "Show Bills" opens the Bills view for that customer alone
            ("Show All Customers" goes back to all), "Open Ledger Statement"
            opens its ledger, "Print Outstanding Statement" prints the
            customer's open invoices to send to them, and "Email Outstanding
            Statement" mails that print to the customer's contacts from the
            company's mailbox (contacts marked "Accounting" are offered first).
          </li>
          <li>
            "Bills" view: the invoices grouped under each customer, with the
            customer's totals on its heading line. The columns are "Invoice No"
            (click it to open the sales invoice), "Customer PO" (from the sales
            order), "Invoice Date", "Due Date", "Invoice Amount ₹", "Credit
            Notes ₹", "Received ₹", "Balance ₹", "Days Overdue" and "Age". The
            small grey line under "Credit Notes" names the credit notes.
          </li>
          <li>
            Tick the box at the left of an invoice to add it to the green line
            above the list, which counts the invoices ticked and what they come
            to ("To Receive"). Ticks stay as you move between pages; "Clear
            Ticks" removes them. "Make Receipt" there makes a draft receipt for
            the ticked invoices of one customer (see Receipts from customers).
          </li>
          <li>
            Both views show 25 lines a page, with a "Search" box above each
            heading and a click on a heading to sort. "Actions ▾" also holds two
            prints for management: "Summary with Ageing" (the ageing boxes and
            one line per customer with its credit limit) and "Summary with
            Bills" (the same, then each customer's open invoices).
          </li>
          <li>
            The customer's "Outstanding Bills" print shows the company heading,
            the customer's name, address, GSTIN, code and credit limit, a
            summary ending in "Balance Receivable", a line saying what the
            customer owes us, the open invoices with their credit notes and
            receipts, the ageing boxes, "Please Pay" (the company's bank account
            from "Bank Account for Payment" under Printing, and a request for
            Form 16A when the customer deducts TDS), "Please Confirm" asking
            them to confirm the balance within 15 days, and the signature.
          </li>
        </ul>
      </>
    ),
  },
  {
    id: "accounts-reports",
    title: "Accounts reports",
    summary:
      "The Profit and Loss Account and the Balance Sheet in the Schedule III form, the Trial Balance of every ledger under its groups, and the Ledger Statement of one ledger with each entry.",
    body: (
      <>
        <p>
          Click "Reports" in the top menu and point at "Accounting". The reports
          there show the company picked at the top right and read straight from
          the books, so every submitted entry is in them. Anyone whose role may
          see accounts can open them. Each has the "Actions ▾" button with
          "Print" and "Download PDF".
        </p>
        <h3>Profit and Loss Account</h3>
        <ul>
          <li>
            The Statement of Profit and Loss in the official form: Schedule III
            for a company, the ICAI form for an LLP or partnership firm. "I.
            Revenue from Operations", "II. Other Income", "III. Total Income",
            "IV. Expenses" with its lines ("(a) Cost of Materials Consumed",
            "Purchases of Stock-in-Trade", "Changes in Inventories of
            Stock-in-Trade", "Employee Benefits Expense", "Finance Costs",
            "Depreciation and Amortisation Expense", "Other Expenses"), "Total
            Expenses", "V. Profit Before Tax", "VI. Tax Expense" ("Current Tax",
            "Deferred Tax") and "VII. Profit for the Year". Each line has its
            "Note No."; the notes carry on from the Balance Sheet's, as the two
            print one after the other. Lines with nothing in either period are
            left out.
          </li>
          <li>
            An LLP or partnership firm has one more step before tax: "V. Profit
            Before Partners' Remuneration and Tax", "VI. Partners'
            Remuneration", "VII. Profit Before Tax", "VIII. Tax Expense" and
            "IX. Profit for the Year". Partners' Remuneration is every expense
            ledger whose name has "Partner" and "Remuneration" or "Salary" in
            it. Interest on partners' capital stays in "Finance Costs". A tax
            ledger with "Deferred" in its name is "Deferred Tax"; the others are
            "Current Tax".
          </li>
          <li>
            "From" starts at the first day of the financial year and "To" at
            today. "Compare With" puts the same period a year before beside it
            ("Same Period Year Before"), or nothing ("None"). "Amounts In" and
            "Expand All" / "Collapse All" work as on the Balance Sheet.
          </li>
          <li>
            Each line is made from the income and expense ledger groups it
            stands for: "Revenue from Operations" is Sales Accounts and Other
            Operating Revenue, "Employee Benefits Expense" is Employee Benefits,
            and so on. As stock is kept item by item, the cost of what was used
            or sold is already in the Purchase of Materials and Purchase of
            Stock-in-Trade ledgers; the statement still shows the working from
            stock.
          </li>
          <li>
            "Cost of Materials Consumed" is the Purchase of Materials ledgers.
            Its note shows "Opening Stock of Materials", "Add: Purchases" (what
            Goods Receipts, Purchase Invoices, Bills of Entry, Purchase Returns,
            Debit Notes and re-costing put on the stock ledgers), "Add: Other
            Stock Movements" (stock adjustments and the like, only when there
            are any) and "Less: Closing Stock of Materials".
          </li>
          <li>
            Stock is "Stock-in-Trade" when its item group's cost ledger is under
            Purchase of Stock-in-Trade (Masters › Items & Stock › Item groups,
            the accounts of each company); all other stock counts as materials.
            For stock-in-trade, "Purchases of Stock-in-Trade" shows what was
            bought, and "Changes in Inventories of Stock-in-Trade" is opening
            stock less closing stock (in brackets when stock went up). Together
            they make the cost of what was sold, so the total of expenses is
            always the total of the expense ledgers.
          </li>
          <li>
            Click a line's arrow, name or amount to see its ledger groups and
            ledgers, and its "Note No." for the note at the right. A ledger
            opens its Ledger Statement for the same From and To.
          </li>
          <li>
            The "Checks" box says whether the profit is the one the Balance
            Sheet shows as on To (when From is the first day of the year), and
            shows the opening and closing stock, the gross profit (revenue less
            materials, stock-in-trade and the change in inventories) and the net
            profit margin.
          </li>
          <li>
            "Actions ▾" › "Print" or "Download PDF" makes the classic boxed
            print: the company heading, "Statement of Profit and Loss for the
            year ended …" (or "for the period … to …"), the lines with their
            notes, "Transferred to Partners' Current Capital Accounts" for a
            firm or LLP, the signature block, then every note.
          </li>
        </ul>
        <h3>Balance Sheet</h3>
        <ul>
          <li>
            The Balance Sheet in the Schedule III form: "I. Capital and
            Liabilities" and "II. Assets", each with its headings ("(1) Capital
            Account", "(2) Non-current Liabilities" …) and lines ("(a) Long-term
            Borrowings", "(b) Trade Payables" …), the "Note No." of each line
            and a "TOTAL". A company reads "(1) Shareholders' Funds" and an LLP
            or partnership firm "(1) Partners' Funds" in place of "Capital
            Account" (a proprietor's business keeps "Capital Account"). Lines
            with nothing on either date are left out, and the letters follow the
            lines shown.
          </li>
          <li>
            "As On" is the date of the balance sheet (today to start with).
            "Compare With" puts the same day a year before beside it ("Year
            Before"), or nothing ("None"); there is no second column for a date
            before the company's "Books Beginning From". "Amounts In" shows the
            figures in Rupees, Thousands, Lakhs or Crores, on the screen and in
            the print. A minus shows in brackets and nil as "-".
          </li>
          <li>
            Each line is made from the ledger groups it stands for (Masters ›
            Accounts › Ledger Groups): "Trade Payables" is Sundry Creditors,
            "Cash and Bank Balances" is Cash-in-Hand, Bank Accounts and Other
            Bank Balances, and a group you added sits on its parent's line. The
            "Capital Account" lines are the groups under Capital Account. The
            profit not yet moved to capital has its own lines: "Profit & Loss
            Account (this year, not yet transferred)", from the first day of the
            financial year to As On, and "Profit & Loss Account (earlier
            years)".
          </li>
          <li>
            Click a line's arrow, its name or its amount to see the ledger
            groups and ledgers behind it under the line; ⇊ "Expand All" before
            "Particulars" opens them all, and ⇈ "Collapse All" folds them all. Click the "Note No." to see the
            note in the "Note" box at the right. A ledger opens its Ledger
            Statement from the start of the year to As On.
          </li>
          <li>
            The "Checks" box at the right says whether assets equal capital and
            liabilities (if not, the opening balances entered on the ledgers do
            not add up), the profit this year and of earlier years, and warns
            when Suspense A/c or Branch / Divisions holds a balance.
          </li>
          <li>
            "Actions ▾" › "Print" or "Download PDF" makes the classic boxed
            print a chartered accountant signs: the company's name, LLPIN or CIN
            and address, "Balance Sheet as at …", Particulars, Note No. and the
            amounts, "Notes on Accounts 1 to n", "Prepared from the books on …"
            and the signature block ("Designated Partner" for an LLP, "Director"
            for a company). Every note follows on the next pages, with its
            groups underlined and the ledgers under them.
          </li>
        </ul>
        <h3>Trial Balance</h3>
        <ul>
          <li>
            "From" starts at the first day of the financial year and "To" at
            today. The "Opening ₹" of each ledger is the opening balance entered
            on it plus everything posted before From; "Debit ₹" and "Credit ₹"
            are what was posted between From and To; "Closing ₹" is the balance
            on To. Balances show "Dr" or "Cr".
          </li>
          <li>
            Ledgers sit under their ledger groups, and each group shows the
            totals of everything under it. Fold a group with its arrow, or use
            "Show levels" to fold the list to a depth. Ledgers with no balance
            and no entries are left out.
          </li>
          <li>
            "Total" at the bottom must show the same debits and credits. If they
            differ, a red line under the list says by how much: the opening
            balances entered on the ledgers do not add up.
          </li>
          <li>Click a ledger to open its Ledger Statement.</li>
        </ul>
        <h3>Ledger Statement</h3>
        <ul>
          <li>
            Pick the "Ledger", and the "From" and "To" dates. Type a few letters
            of the ledger's name, account number or customer or vendor number in
            "Ledger": the box shows the first 50 that match.
          </li>
          <li>
            The first line is the "Opening" balance on From. Each line after it
            is one entry: its date, its number (click it to open the entry),
            "Particulars" (the ledgers on the other side of that entry), the
            debit or credit, and the "Balance ₹" after it. The last line is the
            "Closing" balance with the totals of the period.
          </li>
          <li>
            A cancelled entry shows twice: once as made and once, greyed and
            marked "(cancelled)", taking it back out.
          </li>
          <li>
            "Actions ▾" › "Print" opens the statement for the ledger and dates
            picked, ready to print; "Download PDF" saves the same file. At the
            top is the company heading with "LEDGER STATEMENT" and the period.
            Below it, the "Ledger" box gives a party's address, GSTIN, PAN and
            code, or for any other ledger its group and where that group sits.
            The "Summary" box gives the opening balance, "Total Debit", "Total
            Credit" and the closing balance. Then come the entries as on the
            screen, with the entry's type under its number and its note under
            "Particulars", and the table headings repeat on every page.
          </li>
          <li>
            "Actions ▾" › "Choose Columns…" picks which columns the screen shows
            and in what order ("Date" and "Entry" always show), kept under your
            own sign-in. "Print" and "Download PDF" keep the statement's own
            printed layout with every column.
          </li>
        </ul>
        <Note>
          To check a goods receipt: its Stock ledger (set on the item's main
          item group) shows a debit and "Goods Received but Bills not Received"
          shows the same amount as a credit, with the receipt's number on both.
          The amount is the order rate before GST, plus any charge added to
          stock cost.
        </Note>
      </>
    ),
  },
  {
    id: "users",
    title: "Users",
    summary: "Letting people sign in and choosing what they can do.",
    body: (
      <>
        <p>
          Only people added here can sign in. They sign in with the Google
          account for the email you give. You need the permission to manage
          users to see this screen.
        </p>
        <h3>Add a user</h3>
        <ol>
          <li>Click "Admin" in the top menu, then "Users", then "Add user".</li>
          <li>
            Enter their email (their Google account), full name and "Mobile".
            The mobile number prints under "Our Contact" on the purchase orders
            they make.
          </li>
          <li>Tick their roles. Only an Owner can make someone an Owner.</li>
          <li>
            Tick the companies they may work in. None ticked means all
            companies.
          </li>
          <li>Click "Save".</li>
        </ol>
        <h3>Signature</h3>
        <p>
          Open the user and use "Upload image…" in the "Signature" box: a PNG or
          JPG of their signature on a white or clear background, up to 300 KB.
          It is saved at once, and prints above "Authorised Signatory" on every
          purchase order they submit (a draft is never signed). "Change image…"
          replaces it and "Remove" takes it off. Only the person themselves or
          an Owner can change a signature.
        </p>
        <h3>Stop someone signing in</h3>
        <p>
          Click "Edit" on the user, then "Disable". They can no longer sign in;
          "Enable" lets them back. Their past work stays on record.
        </p>
        <p>
          The Activity column on the right shows who added or changed each user,
          including changes to their roles and companies.
        </p>
      </>
    ),
  },
  {
    id: "roles",
    title: "Roles",
    summary: "Sets of permissions, such as Accountant, Sales or Storekeeper.",
    body: (
      <>
        <p>
          A role is a set of permissions. MyERP comes with standard roles:
          Owner, Accountant, Sales, Purchase, Storekeeper, Production
          supervisor, Quality and Viewer. A person can have more than one role
          and gets everything each allows.
        </p>
        <p>
          Owner can do everything and cannot be changed. Only an Owner can
          change roles.
        </p>
        <h3>Make or change a role</h3>
        <ol>
          <li>
            Click "Admin" in the top menu, then "User roles", then "New role",
            or "Edit" on a role.
          </li>
          <li>
            Give it a name and description, tick the permissions in each area,
            and click "Save".
          </li>
        </ol>
        <p>
          Under Masters, "View, export and print" lets a person see masters and
          download or print their lists, and "Import from a file" lets them
          bring in masters from Excel (they also need "Create and edit"). No
          standard role except Owner has "Import from a file" until you tick it.
        </p>
        <p>
          Roles are never deleted. Standard roles can be edited but not
          disabled. A role you made can be disabled with "Disable" once no
          active user has it; a disabled role cannot be given to anyone
          ("Enable" brings it back).
        </p>
        <p>
          The Activity column on the right shows every change to roles and their
          permissions.
        </p>
      </>
    ),
  },
  {
    id: "change-log",
    title: "Change log",
    summary: "Who changed which master, when, and what it was before.",
    body: (
      <>
        <p>
          MyERP records every change to its masters by itself: companies,
          branches, licences and certificates, ledger groups, ledgers, users and
          roles. Each change shows who made it, when, and the old and new value
          of every field that changed. Nobody can edit or delete the log, not
          even an Owner.
        </p>
        <h3>Where to see it</h3>
        <p>
          The log shows as "Activity" beside the screen it belongs to: in a
          column on the right, or below the screen when the window is narrow,
          such as on a phone. The latest change is at the top.
        </p>
        <ul>
          <li>
            <strong>A company:</strong> the company page shows every change to
            that company's masters. Use the picker next to "Activity" to see
            only one kind of record, such as Ledgers.
          </li>
          <li>
            <strong>Ledger groups:</strong> the Ledger groups screen shows
            changes to groups.
          </li>
          <li>
            <strong>One ledger:</strong> click the ledger; its activity is at
            the bottom of the side panel.
          </li>
          <li>
            <strong>Users and roles:</strong> on the Users and Roles screens.
            You need the permission to manage users.
          </li>
        </ul>
        <h3>Reading an entry</h3>
        <ul>
          <li>
            <strong>Added</strong> lists what was filled in when the record was
            made.
          </li>
          <li>
            <strong>Changed</strong> shows each field as old → new. The old
            value is struck through; "blank" means the field was empty.
          </li>
        </ul>
        <p>
          One "Save" makes one entry, even when it changes several things, such
          as a ledger's balance and its opening bills. A save that fails, or
          changes nothing, adds nothing. The 50 latest changes show first; click
          "Show older changes" for more.
        </p>
        <Note>
          What MyERP sets up for a new company by itself (the Head office
          branch, the standard ledger groups and the Cash ledger) is not listed;
          the company's own entry is.
        </Note>
      </>
    ),
  },
];
