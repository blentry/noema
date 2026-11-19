package noema

import com.fasterxml.jackson.databind.{JsonNode, ObjectMapper}
import com.fasterxml.jackson.databind.node.ObjectNode
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.frontend.Controller
import info.kwarc.mmt.api.objects._
import info.kwarc.mmt.api.modules.Theory
import info.kwarc.mmt.api.symbols.Constant
import info.kwarc.mmt.api.ontology._
import info.kwarc.mmt.lf.Lambda
import scala.jdk.CollectionConverters._
import scala.collection.mutable

/** Discovery proposes contracts; it does not establish arithmetic support. */
class AdoptionOperations(controller: Controller, mapper: ObjectMapper,
                         semantics: SemanticOperations, sources: mutable.Map[String,String]) {
  private val vocabulary = "http://noema.local/discovery?Contract?"
  private def sym(s: String) = Path.parseS(s, NamespaceMap.empty)
  private def params(theory: String, ref: String): ObjectNode =
    mapper.createObjectNode().put("theory", theory).put("term_ref", ref).put("fragment", "QF_LIA")

  def index(): Unit = {
    controller.library.getModules.foreach {
      case t: Theory => MMTExtractor(t)(r => controller.depstore += r)
      case _ =>
    }
  }

  /** Preserve entire files, including dependencies of other declarations in them. */
  def closure(roots: List[String]): List[String] = {
    val files = mutable.LinkedHashSet[String]()
    val visited = mutable.Set[String]()
    val pending = mutable.Queue[String](roots:_*)
    while (pending.nonEmpty) {
      val uri = pending.dequeue()
      if (!visited(uri)) {
        visited += uri
        val path = Path.parse(uri, NamespaceMap.empty)
        val file = sources.getOrElse(uri, throw new IllegalArgumentException("missing source for " + uri))
        if (!files(file)) {
          files += file
          controller.library.getModules.foreach { m =>
            if(sources.get(m.path.toPath).contains(file)) {
              pending.enqueue(m.path.toPath)
              m.getDeclarations.collect { case c: Constant => pending.enqueue(c.path.toPath) }
            }
          }
        }
        controller.get(path) match {
          case t: Theory =>
            t.meta.foreach(p => pending.enqueue(p.toPath))
            t.getIncludes.foreach(p => pending.enqueue(p.toPath))
          case c: Constant =>
            pending.enqueue(c.path.module.toPath)
            (c.tp.toList.flatMap(_.paths) ++ c.df.toList.flatMap(_.paths)).foreach(p => pending.enqueue(p.toPath))
            for (key <- List("precondition", "postcondition", "assumption", "condition"))
              c.metadata.getLinks(sym(vocabulary + key)).foreach(u => pending.enqueue(u.toString))
            for (key <- List("premise", "conclusion", "condition", "parameter_equation", "guard"))
              c.metadata.getLinks(sym("http://noema.local/research?Contract?" + key)).foreach(u => pending.enqueue(u.toString))
          case _ =>
        }
      }
    }
    files.toList.sorted
  }

  def discover(p: JsonNode): ObjectNode = {
    index()
    val result = semantics.base()
    val evaluated = controller.evaluator(Paths(IsConstant))
    val paths = evaluated match {
      case SetResult(rows) => rows.toList.flatMap(_.t.collect { case n: GlobalName => n }).sortBy(_.toPath)
      case _ => throw new IllegalArgumentException("unexpected QMT result")
    }
    val prefix = p.path("archive_path").asText("")
    val tagged = paths.filter { path => controller.get(path) match {
      case c: Constant => sources.get(path.toPath).exists(_.startsWith(prefix)) &&
        c.metadata.getTags.contains(sym(vocabulary + "integer_function"))
      case _ => false
    }}
    val offset = p.path("offset").asInt(0)
    val limit = p.path("limit").asInt(32)
    require(offset >= 0 && limit > 0 && limit <= 256, "invalid discovery page")
    val candidates = result.putArray("candidates")
    tagged.slice(offset, offset + limit).foreach { path =>
      controller.get(path) match {
        case c: Constant if sources.get(path.toPath).exists(_.startsWith(prefix)) &&
            c.metadata.getTags.contains(sym(vocabulary + "integer_function")) =>
          try {
            def links(key: String) = c.metadata.getLinks(sym(vocabulary + key)).map(_.toString)
            val pre = links("precondition"); val post = links("postcondition")
            require(pre.size == 1 && post.size == 1, "contract needs exactly one precondition and postcondition link")
            val assumptions = links("assumption"); val conditions = links("condition")
            require(assumptions.distinct == assumptions && conditions.distinct == conditions, "duplicate condition link")
            val item = mapper.createObjectNode().put("theory", path.module.toPath)
              .put("function_ref", path.toPath).put("precondition_ref", pre.head).put("postcondition_ref", post.head)
            item.set[JsonNode]("assumptions", mapper.valueToTree(assumptions.asJava))
            item.set[JsonNode]("conditions", mapper.valueToTree(conditions.asJava))
            val body = semantics.translate(params(path.module.toPath, path.toPath))
            val before = semantics.translate(params(path.module.toPath, pre.head))
            val after = semantics.translate(params(path.module.toPath, post.head))
            val count = body.path("parameters").size()
            require(body.path("sort").asText() == "Int" && before.path("sort").asText() == "Bool" &&
              after.path("sort").asText() == "Bool", "invalid contract result types")
            require(before.path("parameters").size() == count && after.path("parameters").size() == count + 1,
              "contract arity mismatch")
            List(body, before, after).foreach { term =>
              require(term.path("parameters").elements().asScala.forall(_.path("sort").asText() == "Int"), "only Int parameters supported")
            }
            item.put("arity", count)
            item.set[JsonNode]("source_paths", mapper.valueToTree(closure(List(path.toPath, pre.head, post.head) ++ assumptions ++ conditions).asJava))
            candidates.add(item)
          } catch { case e: Exception =>
            result.withArray("diagnostics").add(mapper.createObjectNode().put("category", "contract")
              .put("severity", "warning").put("uri", path.toPath).put("message", Option(e.getMessage).getOrElse(e.toString)))
          }
        case _ =>
      }
    }
    result.put("query", "Paths(IsConstant)")
    result.put("total", tagged.size)
    result.put("next_offset", math.min(offset + limit, tagged.size))
    result.put("complete", offset + limit >= tagged.size)
    result
  }

  def instantiate(p: JsonNode): ObjectNode = {
    val target = semantics.context(p)
    var body = semantics.term(p, target)
    val names = mutable.ListBuffer[LocalName]()
    var peeling = true
    while (peeling) body match {
      case Lambda(n, tp, b) =>
        require(tp == IntegerLiteral.synType, "only Int parameters supported")
        require(!names.contains(n), "shadowed source parameter")
        names += n; body = b
      case _ => peeling = false
    }
    val values = p.path("bindings").elements().asScala.map { value =>
      require(value.isTextual, "bindings must be native MMT terms")
      val parsed = semantics.parse(value.asText(), target)
      require(parsed.isPlainTerm, "unresolved binding")
      parsed.term
    }.toList
    require(values.size == names.size, "binding arity mismatch")
    val substituted = body ^ Substitution(names.toList.zip(values).map { case (n,t) => Sub(n,t) }:_*)
    val variables = Context(target.toList.filter(_.tp.contains(IntegerLiteral.synType)):_*)
    require(substituted.freeVars.forall(variables.isDeclared), "unbound parameter after substitution")
    val bound = Lambda.applyOrBody(variables, substituted.asInstanceOf[Term])
    val request = mapper.createObjectNode().put("theory", p.path("theory").asText())
      .put("term", controller.presenter.asString(bound)).put("fragment", "QF_LIA")
    semantics.translate(request)
  }
}
