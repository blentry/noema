package noema

import com.fasterxml.jackson.databind.{JsonNode, ObjectMapper}
import com.fasterxml.jackson.databind.node.ObjectNode
import info.kwarc.mmt.api._
import info.kwarc.mmt.api.objects._
import info.kwarc.mmt.api.documents.InterpretationInstructionContext
import info.kwarc.mmt.api.parser.{ParsingUnit, SourceRef, ParseResult}
import info.kwarc.mmt.api.frontend.Controller
import info.kwarc.mmt.api.checking.{Checker, CheckingEnvironment, CheckingUnit, RelationHandler}
import info.kwarc.mmt.api.symbols.Constant
import info.kwarc.mmt.lf.{Apply, ApplyGeneral, Lambda}
import scala.jdk.CollectionConverters._
import scala.collection.mutable

/** Native MMT terms are authoritative. SMT text is an adapter output, not editable knowledge. */
class SemanticOperations(controller: Controller, mapper: ObjectMapper) {
  val syntax = "http://noema.local/arith?QF_Syntax?"
  val arithmetic = "http://noema.local/arith?Ints_Core?"
  def mp(s: String) = Path.parseM(s, NamespaceMap.empty)
  def symbol(s: String) = Path.parseS(s, NamespaceMap.empty)
  def error(category: String, message: String, status: String = "failed"): ObjectNode = {
    val r = base(status)
    val d = mapper.createObjectNode().put("category", category).put("severity", "error").put("message", message)
    r.withArray("diagnostics").add(d); r
  }
  def base(status: String = "completed"): ObjectNode = {
    val r = mapper.createObjectNode().put("operation_status", status)
    r.putArray("diagnostics"); r.putArray("input_refs"); r
  }
  def parse(text: String, context: Context): ParseResult = {
    controller.objectParser(ParsingUnit(SourceRef.anonymous(text), context, text,
      InterpretationInstructionContext(NamespaceMap(context.getIncludes.head))))(ErrorThrower)
  }
  def context(p: JsonNode): Context = {
    var c = Context(mp(p.path("theory").asText()))
    p.path("context").elements().asScala.foreach { v =>
      val name = LocalName(v.path("name").asText())
      if (c.isDeclared(name)) throw new IllegalArgumentException("duplicate context variable")
      val parsed = parse(v.path("type").asText(), c)
      if (!parsed.isPlainTerm) throw new IllegalArgumentException("unresolved context type")
      c = c ++ Context(VarDecl(name, parsed.term))
    }
    c
  }
  def term(p: JsonNode, c: Context): Term = {
    if (p.has("term_ref")) {
      controller.getConstant(symbol(p.path("term_ref").asText())).df.getOrElse(
        throw new IllegalArgumentException("term_ref must refer to a definition"))
    } else {
      val parsed = parse(p.path("term").asText(), c)
      if (!parsed.isPlainTerm) throw new IllegalArgumentException("term has unresolved variables")
      parsed.term
    }
  }
  def parsing(p: JsonNode): ObjectNode = {
    val c = context(p)
    val t = term(p, c)
    val r = base(); r.put("term_xml", t.toNode.toString)
    r.put("term", controller.presenter.asString(t))
    if (p.has("compare_term")) {
      val other = parse(p.path("compare_term").asText(), c)
      r.put("alpha_equivalent", other.isPlainTerm && alpha(t, other.term))
    }
    r
  }
  // MMT substitution applies binder renaming without capture. No beta/eta equivalence is implied.
  def alpha(a: Term, b: Term): Boolean = (a,b) match {
    case (Lambda(an, at, ab), Lambda(bn, bt, bb)) =>
      val fresh = LocalName("_noema_alpha_" + java.util.UUID.randomUUID().toString.replace("-", ""))
      alpha(at, bt) && alpha((ab ^ Substitution(Sub(an, OMV(fresh)))).asInstanceOf[Term],
        (bb ^ Substitution(Sub(bn, OMV(fresh)))).asInstanceOf[Term])
    case (Apply(af, aa), Apply(bf, ba)) => alpha(af,bf) && alpha(aa,ba)
    case (ApplyGeneral(af,aa), ApplyGeneral(bf,ba)) if aa.nonEmpty && ba.nonEmpty =>
      aa.length == ba.length && alpha(af,bf) && aa.zip(ba).forall {case (x,y) => alpha(x,y)}
    case _ => a == b
  }
  def judgment(p: JsonNode): ObjectNode = {
    val c = context(p)
    val left = parse(p.path("term").asText(), c)
    val expected = parse(p.path("type").asText(), c)
    val errors = new ErrorContainer
    val kind = p.path("kind").asText()
    val right = if (kind == "equality") Some(parse(p.path("other").asText(), c)) else None
    if (!Set("has_type", "equality").contains(kind)) return error("judgment", "unsupported LF judgment", "unsupported")
    val free = left.free ++ expected.free ++ right.map(_.free).getOrElse(Context.empty)
    if (free.nonEmpty) return error("judgment", "undeclared free variables")
    val unknown = left.unknown ++ expected.unknown ++ right.map(_.unknown).getOrElse(Context.empty)
    val unit = CheckingUnit(None,c,unknown,Typing(Stack.empty,left.term,expected.term))
    val solver = new info.kwarc.mmt.api.checking.Solver(controller,unit,RuleSet.collectRules(controller,c))
    val solved = if (kind == "has_type") solver.applyMain else {
      val lt = solver.apply(Typing(Stack.empty,left.term,expected.term))
      val rt = solver.apply(Typing(Stack.empty,right.get.term,expected.term))
      lt && rt && solver.apply(Equality(Stack.empty,left.term,right.get.term,Some(expected.term)))
    }
    val complete = solved && solver.getUnsolvedVariables.isEmpty && solver.getSolution.isDefined && solver.getConstraints.isEmpty && solver.getErrors.isEmpty
    val r = base(); r.put("judgment",if(complete) "yes" else "unknown")
    r.put("solved",solved)
    r.put("partial_solution",solver.getPartialSolution.toNode.toString)
    r.put("remaining_unknowns",solver.getUnsolvedVariables.toNode.toString)
    val constraints=r.putArray("remaining_constraints")
    solver.getConstraints.foreach(x=>constraints.add(x.toString))
    solver.getErrors.foreach(x=>r.withArray("diagnostics").add(mapper.createObjectNode()
      .put("category","judgment").put("severity","warning").put("message",x.toString)))
    if(!complete) r.withArray("diagnostics").add(mapper.createObjectNode()
      .put("category","judgment").put("severity","warning")
      .put("message","LF checking did not establish the requested judgment; this is not proof of non-derivability."))
    r
  }

  def query(p: JsonNode): ObjectNode = {
    import info.kwarc.mmt.api.ontology._
    val scope = mp(p.path("scope").asText())
    val theory = controller.getTheory(scope)
    val operation = p.path("operation").asText()
    val parameters = p.path("parameters")
    val limit = p.path("limits").path("max_results").asInt(100)
    require(limit > 0 && limit <= 10000, "invalid query result limit")
    val constants = theory.getConstants
    val paths: List[Path] = operation match {
      case "declarations" => constants.filter(c => !parameters.has("name") || c.name.toString == parameters.path("name").asText()).map(_.path)
      case "types" =>
        val wanted = parse(parameters.path("type").asText(), Context(scope))
        require(wanted.isPlainTerm, "unresolved query type")
        constants.filter(_.tp.contains(wanted.term)).map(_.path)
      case "dependencies" =>
        (theory.getIncludes ++ constants.flatMap(c => c.tp.toList.flatMap(_.paths) ++ c.df.toList.flatMap(_.paths))).distinct
      case _ => return error("query", "operation is outside the QMT whitelist", "unsupported")
    }
    val selected=paths.sortBy(_.toPath).take(limit)
    val evaluated=controller.evaluator(Literals(selected:_*))
    val r=base(); r.put("query_result",evaluated.toNode.toString)
    r.put("truncated",paths.size>limit)
    val refs=r.putArray("candidates"); selected.foreach(x=>refs.add(x.toPath)); r
  }

  case class Expr(text: String, sort: String, numeral: Option[BigInt] = None)
  def translate(p: JsonNode): ObjectNode = {
    if (p.path("fragment").asText("QF_LIA") != "QF_LIA") return error("translation", "unsupported fragment", "unsupported")
    val c = context(p)
    val dependencies = mutable.LinkedHashSet[String]()
    val variables = mutable.LinkedHashMap[LocalName, Expr]()
    val parameters = mapper.createArrayNode()
    def sort(t: Term): String = t match {
      case OMS(n) if n.toPath == syntax + "Int" => "Int"
      case OMS(n) if n.toPath == syntax + "Bool" => "Bool"
      case _ => throw new IllegalArgumentException("unsupported object type: " + t.toString)
    }
    def variable(name: LocalName, tp: Term): Unit = {
      val s = sort(tp); val n = "v" + variables.size
      variables(name) = Expr(n,s)
      parameters.add(mapper.createObjectNode().put("name",name.toString).put("smt_name",n).put("sort",s))
    }
    c.toList.filter(v => v.tp.exists(t => t == IntegerLiteral.synType || t == OMS(symbol(syntax+"Bool"))))
      .foreach(v => variable(v.name, v.tp.get))
    var original = term(p,c)
    var body = original
    var peeling = true
    while (peeling) body match {
      case Lambda(n,tp,b) =>
        if (variables.contains(n)) throw new IllegalArgumentException("shadowed top-level parameter")
        variable(n,tp); body = b
      case _ => peeling = false
    }
    def expand(t: Term, seen: Set[GlobalName]): Term = t match {
      case OMS(n) if !n.toPath.startsWith(arithmetic) && !n.toPath.startsWith(syntax) =>
        val constant = controller.getConstant(n)
        constant.df match {
          case Some(df) =>
            if (seen(n)) throw new IllegalArgumentException("recursive definition")
            dependencies += n.toPath; expand(df, seen+n)
          case None => throw new IllegalArgumentException("uninterpreted symbol: " + n.toPath)
        }
      case ApplyGeneral(f,as) if as.nonEmpty =>
        as.foldLeft(expand(f,seen)) { (fn,a) => fn match {
          case Lambda(n,_,b) => expand((b ^ Substitution(Sub(n,expand(a,seen)))).asInstanceOf[Term],seen)
          case ef => Apply(ef,expand(a,seen))
        }}
      case Apply(f,a) => expand(f,seen) match {
        case Lambda(n,_,b) => expand((b ^ Substitution(Sub(n,expand(a,seen)))).asInstanceOf[Term],seen)
        case ef => Apply(ef,expand(a,seen))
      }
      case _ => t
    }
    def args(t: Term): (Term,List[Term]) = t match {
      case ApplyGeneral(f,as) if as.nonEmpty => val (h,prior)=args(f); (h,prior++as)
      case Apply(f,a) => val (h,as)=args(f); (h,as:+a)
      case OMA(OMS(n),as) if n.toPath.startsWith(arithmetic) => (OMS(n),as)
      case _ => (t,Nil)
    }
    def expression(t: Term): Expr = t match {
      case OMV(n) => variables.getOrElse(n,throw new IllegalArgumentException("unbound variable"))
      case literal: OMLIT if literal.synType == IntegerLiteral.synType =>
        val z = BigInt(literal.valueString)
        Expr(if(z<0) s"(- ${-z})" else z.toString,"Int",Some(z))
      case _ =>
        val (h,as)=args(t)
        h match {
          case OMS(n) if n.toPath.startsWith(arithmetic) =>
            dependencies += n.toPath
            val op=n.name.toString
            val declaration=controller.getConstant(n)
            require(declaration.df.isEmpty, "core primitive has an unexpected definition")
            if (op == "true" || op == "false") {
              require(as.isEmpty && declaration.tp.contains(OMS(symbol(syntax+"Bool"))), "invalid Boolean signature")
              Expr(op,"Bool")
            }
            else {
              val es=as.map(expression)
              val signatures=Map(
                "not" -> (List("Bool"),"Bool","not"),
                "and" -> (List("Bool","Bool"),"Bool","and"),
                "or" -> (List("Bool","Bool"),"Bool","or"),
                "implies" -> (List("Bool","Bool"),"Bool","=>"),
                "ite" -> (List("Bool","Int","Int"),"Int","ite"),
                "bool_ite" -> (List("Bool","Bool","Bool"),"Bool","ite"),
                "bool_eq" -> (List("Bool","Bool"),"Bool","="),
                "int_eq" -> (List("Int","Int"),"Bool","="),
                "int_lt" -> (List("Int","Int"),"Bool","<"),
                "int_le" -> (List("Int","Int"),"Bool","<="),
                "int_gt" -> (List("Int","Int"),"Bool",">"),
                "int_ge" -> (List("Int","Int"),"Bool",">="),
                "int_add" -> (List("Int","Int"),"Int","+"),
                "int_sub" -> (List("Int","Int"),"Int","-"),
                "int_mul" -> (List("Int","Int"),"Int","*"))
              val (ins,out,smt)=signatures.getOrElse(op,throw new IllegalArgumentException("unsupported symbol"))
              val expected=parse((ins:+out).mkString(" ⟶ "),Context(mp("http://noema.local/arith?Ints_Core"))).term
              require(declaration.tp.contains(expected), "canonical operator signature changed")
              require(es.map(_.sort)==ins,"operator type/arity mismatch")
              if(op=="int_mul" && !es.exists(_.numeral.isDefined)) throw new IllegalArgumentException("nonlinear product")
              val numeral=if(es.forall(_.numeral.isDefined) && Set("int_add","int_sub","int_mul")(op)) {
                val List(a,b)=es.map(_.numeral.get)
                Some(if(op=="int_add") a+b else if(op=="int_sub") a-b else a*b)
              } else None
              Expr(s"($smt ${es.map(_.text).mkString(" ")})",out,numeral)
            }
          case _ => throw new IllegalArgumentException("unsupported term: " + t.toString)
        }
    }
    val expanded=expand(body,Set.empty)
    val translated=expression(expanded)
    val parameterContext = Context(variables.toList.map {case (name, value) =>
      VarDecl(name, OMS(symbol(syntax+value.sort)))
    }:_*)
    val expandedTerm = Lambda.applyOrBody(parameterContext, expanded)
    val r=base(); r.put("fragment","QF_LIA"); r.put("expression",translated.text); r.put("sort",translated.sort)
    r.put("expanded_term",controller.presenter.asString(expandedTerm))
    r.set[JsonNode]("parameters",parameters); r.put("term_xml",original.toNode.toString)
    r.put("term",controller.presenter.asString(original))
    val deps=r.putArray("definition_dependencies"); dependencies.foreach(deps.add)
    r.put("translation","noema.mmt-qflia/1")
    r
  }
}
