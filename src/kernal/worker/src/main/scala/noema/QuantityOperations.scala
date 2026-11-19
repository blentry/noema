package noema

import com.fasterxml.jackson.databind.{JsonNode, ObjectMapper}
import com.fasterxml.jackson.databind.node.ObjectNode
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.frontend.Controller
import info.kwarc.mmt.api.objects._
import info.kwarc.mmt.api.ontology._
import info.kwarc.mmt.api.symbols.Constant
import info.kwarc.mmt.lf.{Apply, ApplyGeneral}
import scala.jdk.CollectionConverters._
import scala.collection.mutable

/** Typed quantity declarations yield projections, never empirical or arithmetic support. */
class QuantityOperations(controller: Controller, mapper: ObjectMapper,
                         semantics: SemanticOperations, adoption: AdoptionOperations,
                         sources: mutable.Map[String, String]) {
  private val core = "http://noema.local/quantities?Core?"
  private def symbol(s: String) = Path.parseS(s, NamespaceMap.empty)
  private def constant(s: String) = controller.getConstant(symbol(s))
  private def termType(name: String): Term = OMS(symbol(core + name))
  private var checkedCore = false

  private def checkCore(): Unit = if (!checkedCore) {
    val signatures = List(
      "Real" -> "type", "Dimension" -> "type", "QuantityKind" -> "type",
      "QuantityRole" -> "type", "Unit" -> "type", "Port" -> "type",
      "Subject" -> "type", "Environment" -> "type", "AffineModel" -> "type",
      "ExponentialModel" -> "type",
      "rat" -> "Int ⟶ Int ⟶ Real", "quantity_kind" -> "Dimension ⟶ QuantityKind",
      "point" -> "QuantityRole", "difference" -> "QuantityRole",
      "unit" -> "QuantityKind ⟶ Real ⟶ Real ⟶ Unit",
      "port" -> "QuantityKind ⟶ Unit ⟶ QuantityRole ⟶ Port",
      "affine" -> "Port ⟶ Port ⟶ Subject ⟶ Environment ⟶ Real ⟶ Real ⟶ Real ⟶ Real ⟶ AffineModel",
      "exponential_saturation" -> "Port ⟶ Port ⟶ Subject ⟶ Environment ⟶ Real ⟶ Real ⟶ Real ⟶ Real ⟶ ExponentialModel")
    val context = Context(Path.parseM("http://noema.local/quantities?Core", NamespaceMap.empty))
    signatures.foreach { case (name, signature) =>
      val c = constant(core + name)
      val expected = semantics.parse(signature, context)
      require(expected.isPlainTerm && c.tp.contains(expected.term) && c.df.isEmpty,
        "canonical quantity declaration changed: " + name)
    }
    checkedCore = true
  }

  private def checked(ref: String, kind: String): Constant = {
    val c = constant(ref)
    require(c.tp.contains(termType(kind)), "expected " + kind + " at " + ref)
    c.df.foreach { body =>
      val p = mapper.createObjectNode().put("theory", c.path.module.toPath)
        .put("kind", "has_type").put("term", controller.presenter.asString(body))
        .put("type", controller.presenter.asString(termType(kind)))
      require(semantics.judgment(p).path("judgment").asText() == "yes",
        "quantity definition has no established LF type: " + ref)
    }
    c
  }

  private def args(t: Term): (Term, List[Term]) = t match {
    case ApplyGeneral(f, as) if as.nonEmpty => val (h, prior) = args(f); (h, prior ++ as)
    case Apply(f, a) => val (h, as) = args(f); (h, as :+ a)
    case _ => (t, Nil)
  }

  private def constructor(c: Constant, name: String, arity: Int): List[Term] = {
    val body = c.df.getOrElse(throw new IllegalArgumentException("definition required: " + c.path))
    val (head, as) = args(body)
    require(head == OMS(symbol(core + name)) && as.size == arity,
      "unsupported quantity definition: " + c.path)
    as
  }

  private def uri(t: Term): String = t match {
    case OMS(n) => n.toPath
    case _ => throw new IllegalArgumentException("quantity identity must be a named declaration")
  }

  private def identity(t: Term, kind: String): String = {
    val ref = uri(t)
    val c = checked(ref, kind)
    require(c.df.isEmpty, "opaque " + kind + " identity must not be an alias")
    ref
  }

  private case class Rational(n: BigInt, d: BigInt) {
    def positive: Boolean = n > 0
    def <=(other: Rational): Boolean = n * other.d <= other.n * d
    override def toString: String = if (d == 1) n.toString else s"$n/$d"
  }

  private def rational(t: Term, seen: Set[String] = Set.empty): Rational = {
    val expanded = t match {
      case OMS(n) if !n.toPath.startsWith(core) =>
        require(!seen(n.toPath), "cyclic real constant")
        val c = checked(n.toPath, "Real")
        return rational(c.df.getOrElse(throw new IllegalArgumentException("undefined real constant")), seen + n.toPath)
      case _ => t
    }
    val (h, as) = args(expanded)
    require(h == OMS(symbol(core + "rat")) && as.size == 2, "only exact rational constants supported")
    def integer(x: Term): BigInt = x match {
      case l: OMLIT if l.synType == IntegerLiteral.synType => BigInt(l.valueString)
      case _ => throw new IllegalArgumentException("rational numerator and denominator must be integer literals")
    }
    val numerator = integer(as.head); val denominator = integer(as(1))
    require(denominator != 0, "zero rational denominator")
    val divisor = numerator.gcd(denominator)
    val sign = if (denominator < 0) -1 else 1
    Rational(numerator / divisor * sign, denominator / divisor * sign)
  }

  private def kind(ref: String): ObjectNode = {
    val c = checked(ref, "QuantityKind")
    val a = constructor(c, "quantity_kind", 1)
    mapper.createObjectNode().put("ref", ref).put("category", "quantity_kind")
      .put("dimension", identity(a.head, "Dimension"))
  }

  private def unit(ref: String): ObjectNode = {
    val c = checked(ref, "Unit")
    val a = constructor(c, "unit", 3)
    val k = kind(uri(a.head))
    val scale = rational(a(1)); val offset = rational(a(2))
    require(scale.positive, "unit scale must be positive")
    mapper.createObjectNode().put("ref", ref).put("category", "unit")
      .put("kind", k.path("ref").asText()).put("dimension", k.path("dimension").asText())
      .put("scale", scale.toString).put("offset", offset.toString)
  }

  private def port(ref: String): ObjectNode = {
    val c = checked(ref, "Port")
    val a = constructor(c, "port", 3)
    val k = kind(uri(a.head)); val u = unit(uri(a(1)))
    require(k.path("ref") == u.path("kind"), "port quantity kind differs from its unit")
    val role = uri(a(2))
    require(Set(core + "point", core + "difference")(role), "unsupported quantity role")
    val r = mapper.createObjectNode().put("ref", ref).put("category", "port")
      .put("kind", k.path("ref").asText()).put("dimension", k.path("dimension").asText())
      .put("role", role.stripPrefix(core))
    r.set[JsonNode]("unit", u); r
  }

  private def model(ref: String): ObjectNode = {
    val c = checked(ref, "AffineModel")
    val a = constructor(c, "affine", 8)
    val input = port(uri(a(0))); val output = port(uri(a(1)))
    val subject = identity(a(2), "Subject"); val environment = identity(a(3), "Environment")
    val slope = rational(a(4)); val intercept = rational(a(5))
    val low = rational(a(6)); val high = rational(a(7))
    require(low <= high, "model domain is empty")
    val r = mapper.createObjectNode().put("ref", ref).put("category", "model")
      .put("subject", subject).put("environment", environment)
      .put("slope", slope.toString).put("intercept", intercept.toString)
    r.set[JsonNode]("input", input); r.set[JsonNode]("output", output)
    r.putArray("domain").add(low.toString).add(high.toString)
    r
  }

  private def exponentialModel(ref: String): ObjectNode = {
    val c = checked(ref, "ExponentialModel")
    val a = constructor(c, "exponential_saturation", 8)
    val input = port(uri(a(0))); val output = port(uri(a(1)))
    val subject = identity(a(2), "Subject"); val environment = identity(a(3), "Environment")
    val capacity = rational(a(4)); val rate = rational(a(5))
    val low = rational(a(6)); val high = rational(a(7))
    require(capacity.positive && rate.positive, "exponential parameters must be positive")
    require(low <= high, "model domain is empty")
    val r = mapper.createObjectNode().put("ref", ref).put("category", "exponential_model")
      .put("subject", subject).put("environment", environment)
      .put("capacity", capacity.toString).put("rate", rate.toString)
    r.set[JsonNode]("input", input); r.set[JsonNode]("output", output)
    r.putArray("domain").add(low.toString).add(high.toString)
    r
  }

  def describe(p: JsonNode): ObjectNode = {
    checkCore()
    require(p.path("ref").isTextual, "quantity.describe requires a declaration ref")
    val ref = p.path("ref").asText()
    val c = constant(ref)
    val value = c.tp match {
      case Some(t) if t == termType("Unit") => unit(ref)
      case Some(t) if t == termType("Port") => port(ref)
      case Some(t) if t == termType("AffineModel") => model(ref)
      case Some(t) if t == termType("ExponentialModel") => exponentialModel(ref)
      case Some(t) if t == termType("QuantityKind") => kind(ref)
      case Some(t) if t == termType("Dimension") || t == termType("Subject") || t == termType("Environment") =>
        val name = if (t == termType("Dimension")) "Dimension" else if (t == termType("Subject")) "Subject" else "Environment"
        identity(OMS(symbol(ref)), name)
        mapper.createObjectNode().put("ref", ref).put("category", name.toLowerCase)
      case _ => throw new IllegalArgumentException("unsupported quantity declaration type")
    }
    val result = semantics.base()
    value.fields().asScala.foreach(e => result.set[JsonNode](e.getKey, e.getValue))
    result.set[JsonNode]("source_paths", mapper.valueToTree(adoption.closure(List(ref)).asJava))
    result
  }

  def discover(p: JsonNode): ObjectNode = {
    checkCore(); adoption.index()
    val offset = p.path("offset").asInt(0); val limit = p.path("limit").asInt(32)
    require(offset >= 0 && limit > 0 && limit <= 256, "invalid quantity discovery page")
    val prefix = p.path("archive_path").asText("")
    val paths = controller.evaluator(Paths(IsConstant)) match {
      case SetResult(rows) => rows.toList.flatMap(_.t.collect { case n: GlobalName => n }).sortBy(_.toPath)
      case _ => throw new IllegalArgumentException("unexpected QMT result")
    }
    val matching = paths.filter { p => controller.get(p) match {
      case c: Constant => c.tp.contains(termType("AffineModel")) &&
        sources.get(p.toPath).exists(_.startsWith(prefix))
      case _ => false
    }}
    val result = semantics.base(); val candidates = result.putArray("candidates")
    matching.slice(offset, offset + limit).foreach { path =>
      try {
        val item = model(path.toPath)
        item.set[JsonNode]("source_paths", mapper.valueToTree(adoption.closure(List(path.toPath)).asJava))
        candidates.add(item)
      } catch { case e: Exception =>
        result.withArray("diagnostics").add(mapper.createObjectNode().put("category", "quantity")
          .put("severity", "warning").put("uri", path.toPath)
          .put("message", Option(e.getMessage).getOrElse(e.toString)))
      }
    }
    result.put("query", "Paths(IsConstant)").put("total", matching.size)
      .put("next_offset", math.min(offset + limit, matching.size)).put("complete", offset + limit >= matching.size)
    result
  }
}
