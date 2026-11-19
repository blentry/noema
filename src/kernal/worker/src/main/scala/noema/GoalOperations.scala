package noema

import com.fasterxml.jackson.databind.{JsonNode,ObjectMapper}
import com.fasterxml.jackson.databind.node.ObjectNode
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.frontend.Controller
import info.kwarc.mmt.api.objects._
import info.kwarc.mmt.api.symbols.Constant
import info.kwarc.mmt.api.ontology._
import info.kwarc.mmt.lf.Lambda
import scala.jdk.CollectionConverters._

/** Native applications and discoverable rule endpoints, never scientific acceptance. */
class GoalOperations(controller: Controller, mapper: ObjectMapper, semantics: SemanticOperations,
                     adoption: AdoptionOperations) {
  private val vocabulary = "http://noema.local/research?Contract?"
  private def symbol(s: String) = Path.parseS(s, NamespaceMap.empty)
  def applyProperty(p: JsonNode): ObjectNode = {
    val ref = p.path("ref").asText()
    val declaration = controller.getConstant(symbol(ref))
    require(declaration.df.isDefined && declaration.tp.isDefined, "property has no typed definition")
    val judgment = mapper.createObjectNode().put("theory", symbol(ref).module.toPath)
      .put("kind", "has_type").put("term", controller.presenter.asString(declaration.df.get))
      .put("type", controller.presenter.asString(declaration.tp.get))
    require(semantics.judgment(judgment).path("judgment").asText() == "yes",
      "property definition does not have its declared LF type")
    val request = mapper.createObjectNode().put("theory", symbol(ref).module.toPath)
      .put("term", controller.presenter.asString(declaration.df.get))
    request.set[JsonNode]("bindings", p.path("arguments"))
    request.set[JsonNode]("context", p.path("context"))
    val result = adoption.instantiate(request)
    require(result.path("sort").asText() == "Bool", "a property must return Bool")
    result.put("property_ref", ref)
    result.set[JsonNode]("source_paths", mapper.valueToTree(adoption.closure(List(ref)).asJava))
    result
  }
  def rules(p: JsonNode): ObjectNode = {
    adoption.index()
    val paths = controller.evaluator(Paths(IsConstant)) match {
      case SetResult(rows) => rows.toList.flatMap(_.t.collect {case n: GlobalName => n}).sortBy(_.toPath)
      case _ => throw new IllegalArgumentException("unexpected rule query result")
    }
    val result = semantics.base()
    val items = result.putArray("rules")
    paths.foreach { path => controller.get(path) match {
      case c: Constant if c.metadata.getTags.contains(symbol(vocabulary+"refinement_rule")) =>
        try {
          val item=mapper.createObjectNode().put("ref",path.toPath).put("theory",path.module.toPath)
          for(k <- List("premise","conclusion","condition","parameter_equation","guard"))
            item.set[JsonNode](k,mapper.valueToTree(c.metadata.getLinks(symbol(vocabulary+k)).map(_.toString).asJava))
          require(item.path("conclusion").size() == 1, "a refinement rule needs one conclusion")
          item.set[JsonNode]("source_paths",mapper.valueToTree(adoption.closure(List(path.toPath)).asJava))
          items.add(item)
        } catch { case e: Exception =>
          result.withArray("diagnostics").add(mapper.createObjectNode().put("category","query")
            .put("severity","warning").put("uri",path.toPath).put("message",Option(e.getMessage).getOrElse(e.toString)))
        }
      case _ =>
    }}
    result.put("query","Paths(IsConstant)")
    result
  }
}
