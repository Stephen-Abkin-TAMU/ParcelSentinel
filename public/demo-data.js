/* Fictional, ordered evidence for the capstone presentation. No model or device is connected. */
window.ParcelDemo = {
  date: "Monday, October 12, 2026",
  shortDate: "Oct 12, 2026",
  status: { lock: "Locked", lid: "Closed", package: "Collected", packagePresent: false, lastActivity: "Resident pickup at 2:32 PM", location: "Home entrance" },
  types: {
    delivery: { label: "Delivery", color: "green", icon: "package" },
    irrelevant: { label: "No relevant event", color: "gray", icon: "walk" },
    suspicious: { label: "Needs attention", color: "amber", icon: "shield" },
    retrieval: { label: "Resident pickup", color: "blue", icon: "check" }
  },
  events: [
    {
      id: "EVT-001", timestamp: "2026-10-12T10:24:00-05:00", time: "10:24 AM", type: "delivery", duration: 24,
      title: "A delivery arrives", summary: "A package was placed inside. The lid closed and the box secured.",
      report: "The sample footage shows a courier approaching with a parcel, opening the box through the delivery flow, and placing the parcel inside. The package sensor changes from empty to present. The lid then closes and the local controller reports a locked state. Together, these observations support a normal delivery classification.",
      before: false, after: true, authentication: "Delivery access", outcome: "Package secured", person: "courier",
      findings: ["One parcel was placed in the box.", "The package-presence sensor confirms the placement.", "The lid closed and the latch secured after delivery."],
      steps: [
        { at: 0, label: "Courier approaches", detail: "Motion detected; a person carries a parcel toward the box.", lid: "closed", package: false, lock: "locked", position: 0 },
        { at: 6, label: "Delivery access opens", detail: "The local delivery flow permits access; the lid opens.", lid: "open", package: false, lock: "delivery access", position: 1 },
        { at: 12, label: "Parcel placed inside", detail: "The package-presence sensor changes from empty to present.", lid: "open", package: true, lock: "delivery access", position: 1 },
        { at: 19, label: "Box secured", detail: "The lid closes, the latch locks, and the courier leaves.", lid: "closed", package: true, lock: "locked", position: 2 }
      ]
    },
    {
      id: "EVT-002", timestamp: "2026-10-12T11:08:00-05:00", time: "11:08 AM", type: "irrelevant", duration: 12,
      title: "Just passing by", summary: "A passerby triggered motion. There was no interaction with the box.",
      report: "A person passes through the camera's field of view without stopping at or touching the package box. The motion sensor triggers briefly, while the lid, lock, and package sensors remain unchanged. This sample event is classified as irrelevant to the delivery rather than an access attempt.",
      before: true, after: true, authentication: "No access requested", outcome: "No change to package", person: "passerby",
      findings: ["Motion alone does not indicate a package interaction.", "No access request or lid opening was recorded.", "The delivered package remained present and secured."],
      steps: [
        { at: 0, label: "Motion detected", detail: "A person enters the camera's field of view.", lid: "closed", package: true, lock: "locked", position: 0 },
        { at: 4, label: "Person passes the entrance", detail: "No contact with the box or access request is observed.", lid: "closed", package: true, lock: "locked", position: 1 },
        { at: 9, label: "Motion clears", detail: "The passerby leaves; all box sensors remain unchanged.", lid: "closed", package: true, lock: "locked", position: 2 }
      ]
    },
    {
      id: "EVT-003", timestamp: "2026-10-12T12:16:00-05:00", time: "12:16 PM", type: "suspicious", duration: 18,
      title: "An unsuccessful access attempt", summary: "An invalid PIN and interaction with the lid were recorded. The box stayed locked.",
      report: "The sample sequence shows a person approaching the box, entering an invalid PIN, and then interacting with the lid. The local controller denies access. The lid sensor remains closed and the package sensor remains present throughout the event. This combination is flagged as a potentially suspicious interaction for resident review; it does not establish the person's identity or intent.",
      before: true, after: true, authentication: "Invalid PIN · access denied", outcome: "Package remained secured", person: "visitor",
      findings: ["An invalid PIN was followed by contact with the lid.", "The local controller denied access and the lid stayed closed.", "No package removal is indicated by the sample evidence."],
      steps: [
        { at: 0, label: "Person approaches", detail: "Motion triggers near the secured package box.", lid: "closed", package: true, lock: "locked", position: 0 },
        { at: 5, label: "Access denied", detail: "An invalid PIN is entered; the controller keeps the latch locked.", lid: "closed", package: true, lock: "locked", position: 1 },
        { at: 9, label: "Lid interaction observed", detail: "The person contacts the lid; the lid sensor remains closed.", lid: "closed", package: true, lock: "locked", position: 1 },
        { at: 15, label: "Person leaves", detail: "The package remains present. No successful access is recorded.", lid: "closed", package: true, lock: "locked", position: 2 }
      ]
    },
    {
      id: "EVT-004", timestamp: "2026-10-12T14:32:00-05:00", time: "2:32 PM", type: "retrieval", duration: 21,
      title: "Safely back in your hands", summary: "A valid resident PIN preceded package removal. The empty box secured again.",
      report: "A valid resident PIN is accepted by the local controller before the lid opens. The sample footage then shows the parcel being lifted out, matching the package sensor's transition from present to empty. The lid closes and the latch locks again. The ordered access and sensor evidence supports authorized resident retrieval and completes the delivery's journey.",
      before: true, after: false, authentication: "Valid resident PIN", outcome: "Package collected", person: "resident",
      findings: ["Valid resident access occurred before the lid opened.", "Package removal matches the present-to-empty sensor transition.", "The empty box closed and locked after pickup."],
      steps: [
        { at: 0, label: "Resident approaches", detail: "Motion is detected while the package is still present.", lid: "closed", package: true, lock: "locked", position: 0 },
        { at: 4, label: "Resident access accepted", detail: "A valid PIN permits local access, then the lid opens.", lid: "open", package: true, lock: "resident access", position: 1 },
        { at: 10, label: "Package collected", detail: "The resident removes the parcel; the package sensor reads empty.", lid: "open", package: false, lock: "resident access", position: 1 },
        { at: 17, label: "Ready for the next delivery", detail: "The lid closes and the empty box locks again.", lid: "closed", package: false, lock: "locked", position: 2 }
      ]
    }
  ],
  master: {
    title: "One delivery. The whole story.",
    summary: "A parcel arrived at 10:24 AM and remained secured until an authorized pickup at 2:32 PM. Between those events, a passerby caused no change and an unsuccessful access attempt left the package protected. The final recorded state is an empty, closed, locked box.",
    insights: [
      { icon: "package", title: "Delivery completed", text: "Placement and removal are supported by matching camera observations and package-sensor changes.", references: ["EVT-001", "EVT-004"] },
      { icon: "shield", title: "Protected between events", text: "The sample sensors indicate the parcel remained present during the passerby and denied-access events.", references: ["EVT-002", "EVT-003"] },
      { icon: "key", title: "Access explains the difference", text: "Denied access left the box closed. A later valid resident PIN preceded the successful pickup.", references: ["EVT-003", "EVT-004"] }
    ]
  }
};
