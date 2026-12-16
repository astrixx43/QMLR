# Source verification for the manuscript revision

Checked 12 December 2026 (America/Toronto). These notes document provenance;
the manuscript contains the formatted references.

## Quantum IK comparisons

- **Nigatu et al.** "Quantum Machine Learning and Grover's Algorithm for
  Quantum Optimization of Robotic Manipulators." IEEE Robotics and Automation
  Letters 10(12), 13090-13097 (2025), DOI
  [10.1109/LRA.2025.3627071](https://doi.org/10.1109/LRA.2025.3627071).
  The [arXiv record](https://arxiv.org/abs/2509.07216) links that published DOI;
  publisher-deposited Crossref metadata confirms the venue/year. The
  [provided full-text version](https://arxiv.org/html/2509.07216v1) describes
  training a parameterized FK approximation and using it in a Grover oracle.
  The report does not adopt its reported speedups as evidence for QuIKR.
- **Santos et al.** David O. Santos, Francisco M. de Assis, Elyson A. N.
  Carvalho, Lucas Molina. "A Grover-Operator-Based Quantum Variant of Particle
  Swarm Optimization for Robot Manipulators' Inverse Kinematics: Theory and
  Simulation." IEEE Access 13, 188420-188431 (2025), DOI
  [10.1109/ACCESS.2025.3628560](https://doi.org/10.1109/ACCESS.2025.3628560).
  Verified title, authors, pages and method summary from the
  [DOAJ article API](https://doaj.org/api/articles/ef9af08feab54ac187b4a07220dbc20b)
  and publisher-deposited Crossref metadata. The abstract says QAA identifies
  a suboptimal particle to guide the swarm. Publisher full-text access was
  unavailable; the report confines its description to that verified abstract.
- **Otani et al.** "Quantum computation for robot posture optimization."
  Scientific Reports 15, 28508 (2025), DOI
  [10.1038/s41598-025-12109-0](https://doi.org/10.1038/s41598-025-12109-0).
  [Open full text](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC12334678/fullTextXML)
  states that IK is optimized classically, using COBYLA. Link directions are
  read from observables; link-length weighting and summation are classical.
- **Morghen et al.** Andrea Morghen, Pierluigi Arpenti, Roberto Schiattarella,
  Giovanni Acampora, Bruno Siciliano. "Quantum Closed Loop Inverse Kinematics
  Through Hilbert-Space Encoding of Robot Kinematics."
  [arXiv:2610.33715v1](https://arxiv.org/html/2610.33715v1), 24 October 2026.
  Verified Pauli-expectation pose reconstruction, parameter-shift Jacobian
  information and a hybrid closed-loop IK method. The introduction says the
  objective is not to claim present computational quantum advantage. This is
  a preprint citation, not an assertion of journal publication.

## Real-arm resolution examples

- OpenMANIPULATOR-X's official specification identifies XM430-W350-T motors.
  Verified via the [manufacturer's maintained source](https://github.com/ROBOTIS-GIT/emanual/blob/master/docs/en/platform/openmanipulator_x/specification.md),
  file-blob SHA `11b27ab2b38a589a1b7f43c28a3713b8a04da2ac`. The normal manual
  URL is [arm specification](https://emanual.robotis.com/docs/en/platform/openmanipulator_x/specification/).
  [Actuator specification](https://emanual.robotis.com/docs/en/dxl/x/xm430-w350/)
  states "Resolution 4096 [pulse/rev]" and a 12-bit absolute position sensor.
  Thus 360/4096 = 0.087890625 degrees per output pulse; a full-turn binary
  grid needs k=12 to be no coarser.
- OpenMANIPULATOR-P (RM-P60-RNH) identifies **PH54-200-S500-R** actuators for
  joints 1 and 2. Verified in the
  [manufacturer specification source](https://github.com/ROBOTIS-GIT/emanual/blob/master/docs/en/platform/openmanipulator_p/specification.md),
  file-blob SHA `1e21ce6d9818d79c07f607b8f858ac1812473a2f`.
  [Actuator specification](https://emanual.robotis.com/docs/en/dxl/p/ph54-200-s500-r/)
  states "Resolution 1,003,846 [pulse/rev]". Thus 360/1003846 is approximately
  0.000358620745 degrees per output pulse, requiring k=20 for a binary grid
  no coarser than that increment. This is an effective actuator output pulse
  resolution, not a 20-bit absolute-encoder accuracy claim. Do not substitute
  the different older **H54** model's 501,923-pulse specification.

The main article distinguishes resolution, command granularity, repeatability
and accuracy; these examples do not claim QuIKR currently solves those arms.

## Physical estimator

- Microsoft QDK 1.35.0 local `qdk.estimator.LogicalCounts.estimate` executed
  successfully for all four reported scenarios. The raw JSON contains input
  counts, model formulas, full hardware assumptions, chosen factories and
  output counts. No Azure cloud job was submitted.
- [Beverland et al., arXiv:2211.07629](https://arxiv.org/abs/2211.07629),
  "Assessing requirements to scale to practical quantum advantage" (2022),
  is the framework paper linked by the estimator's own output.
- [Official estimator overview](https://learn.microsoft.com/en-us/azure/quantum/overview-resources-estimator)
  was retrieved; the installed package schema and returned `jobParams` were
  used for exact version-specific definitions rather than assumptions about
  defaults in other releases.
