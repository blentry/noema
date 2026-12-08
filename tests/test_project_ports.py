"""The concept connecting two public ports can have distinct local binding names."""

from tests.vocabulary_fixtures import BASE, ProtocolCase, component


class ProjectPortTests(ProtocolCase):
    def test_two_local_port_names_connect_through_a_concept_key(self):
        producer = self.upload(
            "producer.py", b"def run(inputs, parameters):\n    return {'reading': 23}\n"
        )
        consumer = self.upload(
            "consumer.py",
            b"def run(inputs, parameters):\n    return {'summary': inputs['sample'] + 1}\n",
        )
        self.publish(
            component(
                "probe",
                provides=":Sample",
                properties="""
            :probe n:outputPort [ a n:Port ; n:portName "reading" ; n:concept :Sample ] .
        """,
                states=f""":probe-entry-1 a n:Bound ; n:source <urn:noema:blob:{producer}> ;
            n:next :end . :end a n:Final .""",
            )
        )
        self.publish(
            component(
                "reporter",
                properties="""
            :reporter n:requires :Sample ; n:inputPort [ a n:Port ; n:portName "sample" ; n:concept :Sample ] ;
                n:outputPort [ a n:Port ; n:portName "summary" ; n:concept :Report ] .
        """,
                states=f""":reporter-entry-1 a n:Bound ; n:source <urn:noema:blob:{consumer}> ;
            n:next :end . :end a n:Final .""",
            )
        )
        ready = self.result("plan", goal=self.goal())
        self.assertEqual(ready["status"], "ready")
        self.assertTrue(
            self.ask(
                ready["plan_graph"],
                """
            ?from n:invokes :probe ; n:next ?to ; n:output [ n:portName 'reading' ; n:dataKey ?key ] .
            ?to n:invokes :reporter ; n:input [ n:portName 'sample' ; n:dataKey ?key ] .
        """,
            )
        )
        run = self.result("run", plan=ready["plan_graph"], execution=BASE + "job")
        self.assertEqual(run["data"][BASE + "Report"], 24)

    def test_nested_range_and_unit_on_goal_material_survive_publication(self):
        self.publish(
            component(
                "reader",
                properties="""
            :reader n:requires :Packet ; n:inputPort [ a n:Port ; n:portName "data" ;
                n:concept :Packet ; n:field [ n:pointer "/sample/temp" ;
                n:unitCode "K" ; n:min 0.10 ; n:max 0.30 ] ] .
        """,
            )
        )
        for label, lower, upper, unit, status in (
            ("exact", "0.10", "0.30", "K", "ready"),
            ("upper", "0.1", "0.300001", "K", "blocked"),
            ("unit", "0.1", "0.3", "Cel", "blocked"),
        ):
            with self.subTest(label=label):
                goal = self.goal(
                    f"""n:requires :Report ; n:available :Packet ;
                    n:availablePort [ n:portName "packet" ; n:concept :Packet ;
                    n:field [ n:pointer "/sample/temp" ; n:min {lower} ; n:max {upper} ;
                        n:unitCode "{unit}" ] ]""",
                    name=label,
                )
                self.assertEqual(self.result("plan", goal=goal)["status"], status)

    def test_malformed_port_does_not_publish_half_a_component(self):
        doc = component(
            "invalid",
            properties=":invalid n:inputPort [ a n:Port ; n:portName 'sample' ; n:concept 'wrong' ] .",
        )
        reply = self.request("publish", kind="knowledge", document=doc)
        self.assertIn("error", reply)
        self.assertEqual(self.result("discover", output=BASE + "Report")["candidates"], [])
