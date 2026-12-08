"""Offline SysML 2.0 / KerML 1.0 JSON element records as a native RDF named graph.

KerML 1.0 §10.4 specifies the flat model array, element identities and references.
The pinned SysML schema includes the KerML properties. OMG's SysML OSLC vocabulary
provides RDF terms for both metamodels, including their enumeration literals.

Sources:
https://www.omg.org/spec/KerML/20250201/KerML.json
https://www.omg.org/spec/SysML/20250201/SysML.json
https://www.omg.org/spec/SystemsModelingAPI/20250201/SysML-vocab.ttl
"""

from __future__ import annotations

from functools import cache
from math import isfinite
from uuid import UUID

from pyoxigraph import Dataset, Literal, NamedNode, Quad

from . import rdf


SYSML = "https://www.omg.org/spec/sysml/vocabulary#"
_HAS_PART = NamedNode("http://purl.org/dc/terms/hasPart")
_ARTIFACT = NamedNode(rdf.NOEMA + "InformationArtifact")
_SEQUENCE = NamedNode(rdf.RDF + "Seq")
_PROPERTY_SEQUENCE = NamedNode(rdf.NOEMA + "propertySequence")
_ORDERED_PROPERTY = NamedNode(rdf.NOEMA + "orderedProperty")

# Direct supertypes and newly declared or redefined fields of each metaclass.
# Derived from SysML.json, SHA-256 bb0d8af159cf2cbe4a0df4ed6b903505a57e33d047068e5a50a7008a18d546c5.
# '?' allows null. Brackets mark JSON arrays and their bounds. References contain only @id.
_METACLASSES = {
    "AcceptActionUsage": (
        "ActionUsage",
        {
            "reference": "payloadParameter",
            "reference?": "payloadArgument receiverArgument",
        },
    ),
    "ActionDefinition": ("Behavior OccurrenceDefinition", {"reference[]": "action"}),
    "ActionUsage": ("OccurrenceUsage Step", {"reference[]": "actionDefinition"}),
    "ActorMembership": ("ParameterMembership", {"reference": "ownedActorParameter"}),
    "AllocationDefinition": ("ConnectionDefinition", {"reference[]": "allocation"}),
    "AllocationUsage": ("ConnectionUsage", {"reference[]": "allocationDefinition"}),
    "AnalysisCaseDefinition": ("CaseDefinition", {"reference?": "resultExpression"}),
    "AnalysisCaseUsage": ("CaseUsage", {"reference?": "analysisCaseDefinition resultExpression"}),
    "AnnotatingElement": (
        "Element",
        {
            "reference?": "owningAnnotatingRelationship",
            "reference[1..*]": "annotatedElement",
            "reference[]": "annotation ownedAnnotatingRelationship",
        },
    ),
    "Annotation": (
        "Relationship",
        {
            "reference": "annotatedElement annotatingElement",
            "reference?": "ownedAnnotatingElement owningAnnotatedElement owningAnnotatingElement",
        },
    ),
    "AssertConstraintUsage": ("ConstraintUsage Invariant", {"reference": "assertedConstraint"}),
    "AssignmentActionUsage": (
        "ActionUsage",
        {
            "reference": "referent",
            "reference?": "targetArgument valueExpression",
        },
    ),
    "Association": (
        "Classifier Relationship",
        {
            "reference?": "sourceType",
            "reference[]": "associationEnd relatedType targetType",
        },
    ),
    "AssociationStructure": ("Association Structure", {}),
    "AttributeDefinition": ("DataType Definition", {}),
    "AttributeUsage": ("Usage", {"reference[]": "attributeDefinition"}),
    "Behavior": ("Class", {"reference[]": "parameter step"}),
    "BindingConnector": ("Connector", {}),
    "BindingConnectorAsUsage": ("BindingConnector ConnectorAsUsage", {}),
    "BooleanExpression": ("Expression", {"reference?": "predicate"}),
    "CalculationDefinition": ("ActionDefinition Function", {"reference[]": "calculation"}),
    "CalculationUsage": ("ActionUsage Expression", {"reference?": "calculationDefinition"}),
    "CaseDefinition": (
        "CalculationDefinition",
        {
            "reference": "subjectParameter",
            "reference?": "objectiveRequirement",
            "reference[]": "actorParameter",
        },
    ),
    "CaseUsage": (
        "CalculationUsage",
        {
            "reference": "subjectParameter",
            "reference?": "caseDefinition objectiveRequirement",
            "reference[]": "actorParameter",
        },
    ),
    "Class": ("Classifier", {}),
    "Classifier": ("Type", {"reference[]": "ownedSubclassification"}),
    "CollectExpression": ("OperatorExpression", {}),
    "Comment": ("AnnotatingElement", {"string": "body", "string?": "locale"}),
    "ConcernDefinition": ("RequirementDefinition", {}),
    "ConcernUsage": ("RequirementUsage", {"reference?": "concernDefinition"}),
    "ConjugatedPortDefinition": (
        "PortDefinition",
        {
            "reference": "originalPortDefinition ownedPortConjugator",
        },
    ),
    "ConjugatedPortTyping": (
        "FeatureTyping",
        {
            "reference": "conjugatedPortDefinition portDefinition",
        },
    ),
    "Conjugation": (
        "Relationship",
        {
            "reference": "conjugatedType originalType",
            "reference?": "owningType",
        },
    ),
    "ConnectionDefinition": (
        "AssociationStructure PartDefinition",
        {
            "reference[]": "connectionEnd",
        },
    ),
    "ConnectionUsage": ("ConnectorAsUsage PartUsage", {"reference[]": "connectionDefinition"}),
    "Connector": (
        "Feature Relationship",
        {
            "reference?": "defaultFeaturingType sourceFeature",
            "reference[]": "association connectorEnd relatedFeature targetFeature",
        },
    ),
    "ConnectorAsUsage": ("Connector Usage", {}),
    "ConstraintDefinition": ("OccurrenceDefinition Predicate", {}),
    "ConstraintUsage": (
        "BooleanExpression OccurrenceUsage",
        {
            "reference?": "constraintDefinition",
        },
    ),
    "ConstructorExpression": ("InstantiationExpression", {}),
    "ControlNode": ("ActionUsage", {}),
    "CrossSubsetting": ("Subsetting", {"reference": "crossedFeature crossingFeature"}),
    "DataType": ("Classifier", {}),
    "DecisionNode": ("ControlNode", {}),
    "Definition": (
        "Classifier",
        {
            "boolean?": "isVariation",
            "reference[]": (
                "directedUsage ownedAction ownedAllocation ownedAnalysisCase ownedAttribute "
                "ownedCalculation ownedCase ownedConcern ownedConnection ownedConstraint "
                "ownedEnumeration ownedFlow ownedInterface ownedItem ownedMetadata ownedOccurrence "
                "ownedPart ownedPort ownedReference ownedRendering ownedRequirement ownedState "
                "ownedTransition ownedUsage ownedUseCase ownedVerificationCase ownedView "
                "ownedViewpoint usage variant variantMembership"
            ),
        },
    ),
    "Dependency": ("Relationship", {"reference[1..*]": "client supplier"}),
    "Differencing": ("Relationship", {"reference": "differencingType typeDifferenced"}),
    "Disjoining": (
        "Relationship",
        {
            "reference": "disjoiningType typeDisjoined",
            "reference?": "owningType",
        },
    ),
    "Documentation": ("Comment", {"reference": "documentedElement"}),
    "Element": (
        "",
        {
            "boolean?": "isImpliedIncluded isLibraryElement",
            "reference?": "owner owningMembership owningNamespace owningRelationship",
            "reference[]": (
                "documentation ownedAnnotation ownedElement ownedRelationship textualRepresentation"
            ),
            "string?": "declaredName declaredShortName elementId name qualifiedName shortName",
            "string[]": "aliasIds",
        },
    ),
    "ElementFilterMembership": ("OwningMembership", {"reference": "condition"}),
    "EndFeatureMembership": ("FeatureMembership", {}),
    "EnumerationDefinition": ("AttributeDefinition", {"reference[]": "enumeratedValue"}),
    "EnumerationUsage": ("AttributeUsage", {"reference": "enumerationDefinition"}),
    "EventOccurrenceUsage": ("OccurrenceUsage", {"reference": "eventOccurrence"}),
    "ExhibitStateUsage": ("PerformActionUsage StateUsage", {"reference": "exhibitedState"}),
    "Expose": ("Import", {}),
    "Expression": (
        "Step",
        {
            "boolean?": "isModelLevelEvaluable",
            "reference": "result",
            "reference?": "function",
        },
    ),
    "Feature": (
        "Type",
        {
            "FeatureDirectionKind?": "direction",
            "boolean?": (
                "isComposite isConstant isDerived isEnd isOrdered isPortion isUnique isVariable"
            ),
            "reference": "featureTarget",
            "reference?": (
                "crossFeature endOwningType ownedCrossSubsetting ownedReferenceSubsetting "
                "owningFeatureMembership owningType"
            ),
            "reference[]": (
                "chainingFeature featuringType ownedFeatureChaining ownedFeatureInverting "
                "ownedRedefinition ownedSubsetting ownedTypeFeaturing ownedTyping type"
            ),
        },
    ),
    "FeatureChainExpression": ("OperatorExpression", {"reference": "targetFeature"}),
    "FeatureChaining": ("Relationship", {"reference": "chainingFeature featureChained"}),
    "FeatureInverting": (
        "Relationship",
        {
            "reference": "featureInverted invertingFeature",
            "reference?": "owningFeature",
        },
    ),
    "FeatureMembership": ("OwningMembership", {"reference": "ownedMemberFeature owningType"}),
    "FeatureReferenceExpression": ("Expression", {"reference": "referent"}),
    "FeatureTyping": (
        "Specialization",
        {
            "reference": "type typedFeature",
            "reference?": "owningFeature",
        },
    ),
    "FeatureValue": (
        "OwningMembership",
        {
            "boolean?": "isDefault isInitial",
            "reference": "featureWithValue value",
        },
    ),
    "Flow": (
        "Connector Step",
        {
            "reference?": "payloadFeature sourceOutputFeature targetInputFeature",
            "reference[0..2]": "flowEnd",
            "reference[]": "interaction payloadType",
        },
    ),
    "FlowDefinition": ("ActionDefinition Interaction", {"reference[]": "flowEnd"}),
    "FlowEnd": ("Feature", {}),
    "FlowUsage": ("ActionUsage ConnectorAsUsage Flow", {"reference[]": "flowDefinition"}),
    "ForLoopActionUsage": ("LoopActionUsage", {"reference": "loopVariable seqArgument"}),
    "ForkNode": ("ControlNode", {}),
    "FramedConcernMembership": (
        "RequirementConstraintMembership",
        {
            "reference": "ownedConcern referencedConcern",
        },
    ),
    "Function": (
        "Behavior",
        {
            "boolean?": "isModelLevelEvaluable",
            "reference": "result",
            "reference[]": "expression",
        },
    ),
    "IfActionUsage": (
        "ActionUsage",
        {
            "reference": "ifArgument thenAction",
            "reference?": "elseAction",
        },
    ),
    "Import": (
        "Relationship",
        {
            "VisibilityKind?": "visibility",
            "boolean?": "isImportAll isRecursive",
            "reference": "importOwningNamespace importedElement",
        },
    ),
    "IncludeUseCaseUsage": ("PerformActionUsage UseCaseUsage", {"reference": "useCaseIncluded"}),
    "IndexExpression": ("OperatorExpression", {}),
    "InstantiationExpression": (
        "Expression",
        {
            "reference": "instantiatedType",
            "reference[]": "argument",
        },
    ),
    "Interaction": ("Association Behavior", {}),
    "InterfaceDefinition": ("ConnectionDefinition", {"reference[]": "interfaceEnd"}),
    "InterfaceUsage": ("ConnectionUsage", {"reference[]": "interfaceDefinition"}),
    "Intersecting": ("Relationship", {"reference": "intersectingType typeIntersected"}),
    "Invariant": ("BooleanExpression", {"boolean?": "isNegated"}),
    "InvocationExpression": ("InstantiationExpression", {}),
    "ItemDefinition": ("OccurrenceDefinition Structure", {}),
    "ItemUsage": ("OccurrenceUsage", {"reference[]": "itemDefinition"}),
    "JoinNode": ("ControlNode", {}),
    "LibraryPackage": ("Package", {"boolean?": "isStandard"}),
    "LiteralBoolean": ("LiteralExpression", {"boolean?": "value"}),
    "LiteralExpression": ("Expression", {}),
    "LiteralInfinity": ("LiteralExpression", {}),
    "LiteralInteger": ("LiteralExpression", {"integer?": "value"}),
    "LiteralRational": ("LiteralExpression", {"number?": "value"}),
    "LiteralString": ("LiteralExpression", {"string?": "value"}),
    "LoopActionUsage": ("ActionUsage", {"reference": "bodyAction"}),
    "Membership": (
        "Relationship",
        {
            "VisibilityKind?": "visibility",
            "reference": "memberElement membershipOwningNamespace",
            "string?": "memberElementId memberName memberShortName",
        },
    ),
    "MembershipExpose": ("Expose MembershipImport", {}),
    "MembershipImport": ("Import", {"reference": "importedMembership"}),
    "MergeNode": ("ControlNode", {}),
    "Metaclass": ("Structure", {}),
    "MetadataAccessExpression": ("Expression", {"reference": "referencedElement"}),
    "MetadataDefinition": ("ItemDefinition Metaclass", {}),
    "MetadataFeature": ("AnnotatingElement Feature", {"reference?": "metaclass"}),
    "MetadataUsage": ("ItemUsage MetadataFeature", {"reference?": "metadataDefinition"}),
    "Multiplicity": ("Feature", {}),
    "MultiplicityRange": (
        "Multiplicity",
        {
            "reference": "upperBound",
            "reference?": "lowerBound",
            "reference[1..2]": "bound",
        },
    ),
    "Namespace": (
        "Element",
        {
            "reference[]": (
                "importedMembership member membership ownedImport ownedMember ownedMembership"
            ),
        },
    ),
    "NamespaceExpose": ("Expose NamespaceImport", {}),
    "NamespaceImport": ("Import", {"reference": "importedNamespace"}),
    "NullExpression": ("Expression", {}),
    "ObjectiveMembership": ("FeatureMembership", {"reference": "ownedObjectiveRequirement"}),
    "OccurrenceDefinition": ("Class Definition", {"boolean?": "isIndividual"}),
    "OccurrenceUsage": (
        "Usage",
        {
            "PortionKind?": "portionKind",
            "boolean?": "isIndividual",
            "reference?": "individualDefinition",
            "reference[]": "occurrenceDefinition",
        },
    ),
    "OperatorExpression": ("InvocationExpression", {"string?": "operator"}),
    "OwningMembership": (
        "Membership",
        {
            "reference": "ownedMemberElement",
            "string?": "ownedMemberElementId ownedMemberName ownedMemberShortName",
        },
    ),
    "Package": ("Namespace", {"reference[]": "filterCondition"}),
    "ParameterMembership": ("FeatureMembership", {"reference": "ownedMemberParameter"}),
    "PartDefinition": ("ItemDefinition", {}),
    "PartUsage": ("ItemUsage", {"reference[]": "partDefinition"}),
    "PayloadFeature": ("Feature", {}),
    "PerformActionUsage": ("ActionUsage EventOccurrenceUsage", {"reference": "performedAction"}),
    "PortConjugation": (
        "Conjugation",
        {
            "reference": "conjugatedPortDefinition originalPortDefinition",
        },
    ),
    "PortDefinition": (
        "OccurrenceDefinition Structure",
        {
            "reference?": "conjugatedPortDefinition",
        },
    ),
    "PortUsage": ("OccurrenceUsage", {"reference[]": "portDefinition"}),
    "Predicate": ("Function", {}),
    "Redefinition": ("Subsetting", {"reference": "redefinedFeature redefiningFeature"}),
    "ReferenceSubsetting": ("Subsetting", {"reference": "referencedFeature referencingFeature"}),
    "ReferenceUsage": ("Usage", {}),
    "Relationship": (
        "Element",
        {
            "boolean?": "isImplied",
            "reference?": "owningRelatedElement",
            "reference[]": "ownedRelatedElement relatedElement source target",
        },
    ),
    "RenderingDefinition": ("PartDefinition", {"reference[]": "rendering"}),
    "RenderingUsage": ("PartUsage", {"reference?": "renderingDefinition"}),
    "RequirementConstraintMembership": (
        "FeatureMembership",
        {
            "RequirementConstraintKind?": "kind",
            "reference": "ownedConstraint referencedConstraint",
        },
    ),
    "RequirementDefinition": (
        "ConstraintDefinition",
        {
            "reference": "subjectParameter",
            "reference[]": (
                "actorParameter assumedConstraint framedConcern requiredConstraint "
                "stakeholderParameter"
            ),
            "string?": "reqId",
            "string[]": "text",
        },
    ),
    "RequirementUsage": (
        "ConstraintUsage",
        {
            "reference": "subjectParameter",
            "reference?": "requirementDefinition",
            "reference[]": (
                "actorParameter assumedConstraint framedConcern requiredConstraint "
                "stakeholderParameter"
            ),
            "string?": "reqId",
            "string[]": "text",
        },
    ),
    "RequirementVerificationMembership": (
        "RequirementConstraintMembership",
        {
            "reference": "ownedRequirement verifiedRequirement",
        },
    ),
    "ResultExpressionMembership": ("FeatureMembership", {"reference": "ownedResultExpression"}),
    "ReturnParameterMembership": ("ParameterMembership", {}),
    "SatisfyRequirementUsage": (
        "AssertConstraintUsage RequirementUsage",
        {
            "reference": "satisfiedRequirement satisfyingFeature",
        },
    ),
    "SelectExpression": ("OperatorExpression", {}),
    "SendActionUsage": (
        "ActionUsage",
        {
            "reference": "payloadArgument",
            "reference?": "receiverArgument senderArgument",
        },
    ),
    "Specialization": (
        "Relationship",
        {
            "reference": "general specific",
            "reference?": "owningType",
        },
    ),
    "StakeholderMembership": ("ParameterMembership", {"reference": "ownedStakeholderParameter"}),
    "StateDefinition": (
        "ActionDefinition",
        {
            "boolean?": "isParallel",
            "reference?": "doAction entryAction exitAction",
            "reference[]": "state",
        },
    ),
    "StateSubactionMembership": (
        "FeatureMembership",
        {
            "StateSubactionKind?": "kind",
            "reference": "action",
        },
    ),
    "StateUsage": (
        "ActionUsage",
        {
            "boolean?": "isParallel",
            "reference?": "doAction entryAction exitAction",
            "reference[]": "stateDefinition",
        },
    ),
    "Step": ("Feature", {"reference[]": "behavior parameter"}),
    "Structure": ("Class", {}),
    "Subclassification": (
        "Specialization",
        {
            "reference": "subclassifier superclassifier",
            "reference?": "owningClassifier",
        },
    ),
    "SubjectMembership": ("ParameterMembership", {"reference": "ownedSubjectParameter"}),
    "Subsetting": (
        "Specialization",
        {
            "reference": "subsettedFeature subsettingFeature",
            "reference?": "owningFeature",
        },
    ),
    "Succession": ("Connector", {}),
    "SuccessionAsUsage": ("ConnectorAsUsage Succession", {}),
    "SuccessionFlow": ("Flow Succession", {}),
    "SuccessionFlowUsage": ("FlowUsage SuccessionFlow", {}),
    "TerminateActionUsage": ("ActionUsage", {"reference?": "terminatedOccurrenceArgument"}),
    "TextualRepresentation": (
        "AnnotatingElement",
        {
            "reference": "representedElement",
            "string": "body language",
        },
    ),
    "TransitionFeatureMembership": (
        "FeatureMembership",
        {
            "TransitionFeatureKind?": "kind",
            "reference": "transitionFeature",
        },
    ),
    "TransitionUsage": (
        "ActionUsage",
        {
            "reference": "source succession target",
            "reference[]": "effectAction guardExpression triggerAction",
        },
    ),
    "TriggerInvocationExpression": ("InvocationExpression", {"TriggerKind?": "kind"}),
    "Type": (
        "Namespace",
        {
            "boolean?": "isAbstract isConjugated isSufficient",
            "reference?": "multiplicity ownedConjugator",
            "reference[]": (
                "differencingType directedFeature endFeature feature featureMembership "
                "inheritedFeature inheritedMembership input intersectingType output "
                "ownedDifferencing ownedDisjoining ownedEndFeature ownedFeature "
                "ownedFeatureMembership ownedIntersecting ownedSpecialization ownedUnioning "
                "unioningType"
            ),
        },
    ),
    "TypeFeaturing": (
        "Relationship",
        {
            "reference": "featureOfType featuringType",
            "reference?": "owningFeatureOfType",
        },
    ),
    "Unioning": ("Relationship", {"reference": "typeUnioned unioningType"}),
    "Usage": (
        "Feature",
        {
            "boolean?": "isReference isVariation mayTimeVary",
            "reference?": "owningDefinition owningUsage",
            "reference[]": (
                "definition directedUsage nestedAction nestedAllocation nestedAnalysisCase "
                "nestedAttribute nestedCalculation nestedCase nestedConcern nestedConnection "
                "nestedConstraint nestedEnumeration nestedFlow nestedInterface nestedItem "
                "nestedMetadata nestedOccurrence nestedPart nestedPort nestedReference "
                "nestedRendering nestedRequirement nestedState nestedTransition nestedUsage "
                "nestedUseCase nestedVerificationCase nestedView nestedViewpoint usage variant "
                "variantMembership"
            ),
        },
    ),
    "UseCaseDefinition": ("CaseDefinition", {"reference[]": "includedUseCase"}),
    "UseCaseUsage": (
        "CaseUsage",
        {
            "reference?": "useCaseDefinition",
            "reference[]": "includedUseCase",
        },
    ),
    "VariantMembership": ("OwningMembership", {"reference": "ownedVariantUsage"}),
    "VerificationCaseDefinition": ("CaseDefinition", {"reference[]": "verifiedRequirement"}),
    "VerificationCaseUsage": (
        "CaseUsage",
        {
            "reference?": "verificationCaseDefinition",
            "reference[]": "verifiedRequirement",
        },
    ),
    "ViewDefinition": (
        "PartDefinition",
        {
            "reference?": "viewRendering",
            "reference[]": "satisfiedViewpoint view viewCondition",
        },
    ),
    "ViewRenderingMembership": (
        "FeatureMembership",
        {
            "reference": "ownedRendering referencedRendering",
        },
    ),
    "ViewUsage": (
        "PartUsage",
        {
            "reference?": "viewDefinition viewRendering",
            "reference[]": "exposedElement satisfiedViewpoint viewCondition",
        },
    ),
    "ViewpointDefinition": ("RequirementDefinition", {"reference[]": "viewpointStakeholder"}),
    "ViewpointUsage": (
        "RequirementUsage",
        {
            "reference?": "viewpointDefinition",
            "reference[]": "viewpointStakeholder",
        },
    ),
    "WhileLoopActionUsage": (
        "LoopActionUsage",
        {
            "reference": "whileArgument",
            "reference?": "untilArgument",
        },
    ),
}

_ENUMS = {
    "FeatureDirectionKind": ("in", "inout", "out"),
    "PortionKind": ("timeslice", "snapshot"),
    "RequirementConstraintKind": ("assumption", "requirement"),
    "StateSubactionKind": ("entry", "do", "exit"),
    "TransitionFeatureKind": ("trigger", "guard", "effect"),
    "TriggerKind": ("when", "at", "after"),
    "VisibilityKind": ("private", "protected", "public"),
}


@cache
def _metaclass(name: str) -> tuple[frozenset[str], dict[str, str]]:
    bases, declarations = _METACLASSES[name]
    types = {name}
    properties = {}
    for base in bases.split():
        inherited_types, inherited_properties = _metaclass(base)
        types.update(inherited_types)
        properties.update(inherited_properties)
    for shape, fields in declarations.items():
        properties.update(dict.fromkeys(fields.split(), shape))
    return frozenset(types), properties


def _element_iri(value: object, path: str) -> NamedNode:
    if isinstance(value, str):
        try:
            identifier = UUID(value)
        except ValueError:
            pass
        else:
            if str(identifier) == value.lower():
                return NamedNode(identifier.urn)
    raise ValueError(f"{path} must be a hyphenated UUID")


def _object(value, kind: str, path: str) -> NamedNode | Literal:
    if kind == "reference":
        if isinstance(value, dict) and value.keys() == {"@id"}:
            return _element_iri(value["@id"], f"{path}.@id")
    elif kind in _ENUMS:
        if value in _ENUMS[kind]:
            return NamedNode(SYSML + value)
    elif kind == "string" and isinstance(value, str):
        return Literal(value)
    elif kind == "boolean" and isinstance(value, bool):
        return Literal(value)
    elif kind in {"integer", "number"}:
        if type(value) is int:
            return Literal(value)
        if type(value) is float and isfinite(value):
            if kind == "number":
                return Literal(value)
            if value.is_integer():
                return Literal(int(value))
    raise ValueError(f"{path} requires {kind}, got {value!r}")


_ARRAY_BOUNDS = {"": (0, None), "1..*": (1, None), "0..2": (0, 2), "1..2": (1, 2)}


def _objects(value, shape: str, path: str) -> list[NamedNode | Literal]:
    if shape.endswith("]"):
        kind, bounds = shape.removesuffix("]").split("[")
        if not isinstance(value, list):
            raise ValueError(f"{path} requires an array")
        minimum, maximum = _ARRAY_BOUNDS[bounds]
        if len(value) < minimum or (maximum is not None and len(value) > maximum):
            raise ValueError(f"{path} array size {len(value)} outside {shape}")
        return [_object(item, kind, f"{path}[{i}]") for i, item in enumerate(value)]
    if value is None and shape.endswith("?"):
        return []
    return [_object(value, shape.removesuffix("?"), path)]


def import_model(document: list[dict], model_iri: str) -> tuple[Dataset, dict]:
    """Import a decoded KerML §10.4 model array into the graph named by model_iri.

    Records may omit properties (e.g. API projections). Each must supply @id
    and @type. Element IRIs are urn:uuid:... even for references outside this
    document. An element is a model information artifact. Typing of a feature
    or usage stays a model relationship. RDF types use the OMG metaclasses.

    The report lists unmapped_elements (id, type), unmapped_properties (id,
    type, property, value) and unresolved_references (id, property, target).
    Known Element fields are imported even on an unrecognized metaclass.
    Malformed identities, duplicate records or invalid mapped values raise
    ValueError. This adapter does not check whole-model well-formedness.
    """
    if not isinstance(document, list):
        raise ValueError("model document must be an array of element records")
    if not isinstance(model_iri, str):
        raise ValueError("model_iri must be an absolute IRI string")
    graph = NamedNode(model_iri)
    records = {}
    for i, record in enumerate(document):
        if not isinstance(record, dict):
            raise ValueError(f"record[{i}] must be an object")
        element = _element_iri(record.get("@id"), f"record[{i}].@id")
        if element in records:
            raise ValueError(f"duplicate element @id {record['@id']}")
        kind = record.get("@type")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError(f"record[{i}].@type must be a nonempty metaclass name")
        if record.get("elementId") is not None and record["elementId"] != record["@id"]:
            raise ValueError(f"record[{i}].elementId must equal @id")
        records[element] = record

    dataset = Dataset()
    dataset.add(Quad(graph, rdf.RDF_TYPE, _ARTIFACT, graph))
    report = {
        "model_iri": model_iri,
        "element_count": len(records),
        "unmapped_elements": [],
        "unmapped_properties": [],
        "unresolved_references": [],
    }
    for element in sorted(records, key=lambda node: node.value):
        record = records[element]
        identity = {"id": record["@id"], "type": record["@type"]}
        metaclass = record["@type"]
        if metaclass not in _METACLASSES:
            report["unmapped_elements"].append(identity)
            metaclass = "Element"
        ancestors, properties = _metaclass(metaclass)
        if graph != element:
            dataset.add(Quad(graph, _HAS_PART, element, graph))
        dataset.add(Quad(element, rdf.RDF_TYPE, _ARTIFACT, graph))
        for name in ancestors:
            dataset.add(Quad(element, rdf.RDF_TYPE, NamedNode(SYSML + name), graph))

        for key in sorted(record.keys() - {"@id", "@type"}):
            value = record[key]
            if key not in properties:
                report["unmapped_properties"].append({**identity, "property": key, "value": value})
                continue
            shape = properties[key]
            terms = _objects(value, shape, f"{record['@id']}.{key}")
            predicate = NamedNode(SYSML + key)
            for term in dict.fromkeys(terms):
                dataset.add(Quad(element, predicate, term, graph))
                if shape.startswith("reference") and term not in records:
                    report["unresolved_references"].append(
                        {
                            "id": record["@id"],
                            "property": key,
                            "target": term.value.removeprefix("urn:uuid:"),
                        }
                    )
            # RDF edges form a set. Keep the positions (including repetitions)
            # when that set alone cannot reconstruct the source array.
            if len(terms) > 1:
                sequence = NamedNode(f"{element.value}#{key}")
                dataset.add(Quad(element, _PROPERTY_SEQUENCE, sequence, graph))
                dataset.add(Quad(sequence, rdf.RDF_TYPE, _SEQUENCE, graph))
                dataset.add(Quad(sequence, _ORDERED_PROPERTY, predicate, graph))
                for position, term in enumerate(terms, 1):
                    dataset.add(Quad(sequence, NamedNode(f"{rdf.RDF}_{position}"), term, graph))
        label = record.get("name") or record.get("declaredName")
        if label:
            dataset.add(Quad(element, rdf.RDFS_LABEL, Literal(label), graph))
    return dataset, report
