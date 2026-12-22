"""What every ModelClient does. Fixtures: `client`, and `answerable_call`, a call the client can answer."""


class ModelClientSuite:
    async def test_model_answer_fits_the_output_model_asked_for(self, client, answerable_call):
        result = await client.complete(answerable_call)

        assert isinstance(result.parsed, answerable_call.output_model)

    async def test_model_result_names_the_provider(self, client, answerable_call):
        assert (await client.complete(answerable_call)).provider != ""

    async def test_model_result_names_the_model(self, client, answerable_call):
        assert (await client.complete(answerable_call)).model != ""

    async def test_model_result_counts_at_least_one_try(self, client, answerable_call):
        assert (await client.complete(answerable_call)).tries >= 1
