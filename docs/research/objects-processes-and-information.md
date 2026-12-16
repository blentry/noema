# Objects, Processes and Information in BFO

A scale, a weighing and the file containing the reading each have a distinct identity. BFO supplies terminology for physical objects, qualities and processes. IAO describes information content. These distinctions help an author state what a reading describes and which activity produced it. [ISO 21838-2 electronic annex][iso] · [Official BFO definitions][bfo-text] · [IAO release][iao]

## From a Weighing to a Claim

| Item | What to identify |
| --- | --- |
| Physical object | The specific scale and the sample in a particular state. |
| Procedure | The component definition for acquiring and checking the reading. |
| Activity | The actual weighing, including its time and operating conditions. |
| Information | The reading and the bytes that record it. |
| Judgment | The evidence supporting a claim about the reading within a defined scope. |

An author can assign separate identifiers to a scale, an acquisition and a reading. IAO's *is about* relation identifies the object the reading describes. PROV usage and generation relations express provenance. A simulated reading has its own provenance leading to the simulation. [PROV-O](https://www.w3.org/TR/2013/REC-prov-o-20130430/)

## Applying the Distinctions

Use a port's concept and semantics to describe quantity kind, unit, role, subject and protocol. Record the actual source separately from the content digest. Two acquisitions can produce identical bytes. Copying a file preserves the same observation.

When contract validation uses a type witness, the author supplies the relation, direction and basis for adopting it. Unit conversion and other numerical transformations require explicit steps. For the same water sample, an initial temperature of 10 °C corresponds to 283.15 K, while a rise of 10 °C corresponds to a difference of 10 K.

Reading a value from a file can establish that the expected value was returned. Assessing scale accuracy also requires calibration, independent measurements and error bounds. [Domain model](../architecture/domain-model.md) · [Checks and physical evidence](../architecture/evidence-and-assessment.md)

[iso]: https://standards.iso.org/iso-iec/21838/-2/ed-1/en/
[bfo-text]: https://raw.githubusercontent.com/BFO-ontology/BFO-2020/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/BFO-2020-text.pdf
[iao]: https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl
